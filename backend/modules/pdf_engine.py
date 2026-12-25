"""PDF validation, text extraction, and safe file management using PyMuPDF."""

import logging
import os
import re
import uuid
from dataclasses import dataclass
from pathlib import Path, PurePosixPath, PureWindowsPath

import pymupdf

# Ensure .env is loaded through the existing configuration module
import backend.config  # noqa: F401

logger = logging.getLogger(__name__)

BASE_DIR = Path(__file__).resolve().parent.parent.parent
DEFAULT_UPLOAD_DIR = BASE_DIR / "uploads"
DEFAULT_OUTPUT_DIR = BASE_DIR / "outputs"
DEFAULT_MAX_UPLOAD_SIZE_MB = 10
BYTES_PER_MB = 1024 * 1024
UPLOAD_CHUNK_SIZE = 1024 * 1024  # 1 MB chunks
PDF_MAGIC_BYTES = b"%PDF-"
PDF_HEADER_SCAN_LIMIT = 1024
DOCUMENT_ID_PATTERN = re.compile(r"^[0-9a-f]{32}$")
CONTROL_CHARS_PATTERN = re.compile(r"[\x00-\x1f\x7f]")


class PDFEngineError(Exception):
    """Base exception for PDF engine errors with a safe user-facing message."""

    def __init__(self, message: str, status_code: int = 500) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


class PDFValidationError(PDFEngineError):
    """Raised when a PDF filename, content header, size, or document ID is invalid."""

    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message, status_code=status_code)


class PDFFileTooLargeError(PDFEngineError):
    """Raised when an uploaded PDF exceeds the configured maximum file size."""

    def __init__(self, message: str) -> None:
        super().__init__(message, status_code=413)


class PDFCorruptedError(PDFEngineError):
    """Raised when a PDF cannot be opened, is encrypted, or has corrupted structure."""

    def __init__(self, message: str) -> None:
        super().__init__(message, status_code=400)


class PDFNoTextError(PDFEngineError):
    """Raised when a readable PDF contains no extractable text."""

    def __init__(
        self,
        message: str = (
            "No extractable text was found in this PDF. "
            "It may be scanned or image-based; OCR is not supported."
        ),
    ) -> None:
        super().__init__(message, status_code=422)


class PDFNotFoundError(PDFEngineError):
    """Raised when an extracted text file cannot be found for a document ID."""

    def __init__(
        self,
        message: str = "Extracted text file was not found for the given document ID.",
    ) -> None:
        super().__init__(message, status_code=404)


class PDFProcessingError(PDFEngineError):
    """Raised when an unexpected internal error occurs during PDF processing."""

    def __init__(
        self,
        message: str = "An unexpected error occurred while processing the PDF file.",
    ) -> None:
        super().__init__(message, status_code=500)


@dataclass(frozen=True)
class PageText:
    """Extracted text metadata for a single PDF page."""

    page_number: int
    text: str
    word_count: int


@dataclass(frozen=True)
class PDFExtractionResult:
    """Structured result returned after extracting text from a PDF document."""

    document_id: str
    original_filename: str
    total_pages: int
    total_words: int
    extracted_text: str
    pages: list[PageText]


def _resolve_configured_dir(env_name: str, default_dir: Path) -> Path:
    """Resolve a storage directory from environment variables and ensure it exists."""
    raw_value = os.getenv(env_name, "").strip()
    target = Path(raw_value) if raw_value else default_dir
    if not target.is_absolute():
        target = BASE_DIR / target

    resolved = target.resolve()
    try:
        resolved.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        logger.error("Failed to create configured directory for %s (%s).", env_name, type(exc).__name__)
        raise PDFProcessingError("Storage directory is unavailable.") from exc
    return resolved


def get_upload_dir() -> Path:
    """Return the resolved directory used to store uploaded PDF files."""
    return _resolve_configured_dir("UPLOAD_DIR", DEFAULT_UPLOAD_DIR)


def get_output_dir() -> Path:
    """Return the resolved directory used to store extracted text files."""
    return _resolve_configured_dir("OUTPUT_DIR", DEFAULT_OUTPUT_DIR)


def get_max_upload_size_bytes() -> int:
    """Return the configured maximum PDF upload size in bytes."""
    raw_value = os.getenv("MAX_UPLOAD_SIZE_MB", "").strip()
    if not raw_value:
        return DEFAULT_MAX_UPLOAD_SIZE_MB * BYTES_PER_MB
    try:
        size_mb = int(raw_value)
    except ValueError:
        size_mb = DEFAULT_MAX_UPLOAD_SIZE_MB
    if size_mb <= 0:
        size_mb = DEFAULT_MAX_UPLOAD_SIZE_MB
    return size_mb * BYTES_PER_MB


def _resolve_safe_path(base_dir: Path, filename: str) -> Path:
    """Resolve a filename inside base_dir and reject any path traversal attempt."""
    base_resolved = base_dir.resolve()
    candidate = (base_resolved / filename).resolve()
    if candidate.parent != base_resolved or not candidate.is_relative_to(base_resolved):
        raise PDFValidationError("Invalid file path requested.")
    return candidate


def generate_document_id() -> str:
    """Generate a unique, filesystem-safe hexadecimal document identifier."""
    return uuid.uuid4().hex


def validate_document_id(document_id: object) -> str:
    """Validate that a document ID matches the strict 32-char lowercase hex format."""
    if not isinstance(document_id, str):
        raise PDFValidationError("Invalid document ID format.")

    cleaned = document_id.strip()
    if not DOCUMENT_ID_PATTERN.fullmatch(cleaned):
        raise PDFValidationError("Invalid document ID format.")

    return cleaned


def sanitize_original_filename(filename: str | None) -> str:
    """Return a display-safe basename stripped of directories and control characters.

    Note: This value is strictly for API metadata and must never be used as a storage path.
    """
    if not filename or not isinstance(filename, str):
        return "document.pdf"

    # Strip both Windows and POSIX directory components
    cleaned = CONTROL_CHARS_PATTERN.sub("", filename).strip()
    basename = PurePosixPath(PureWindowsPath(cleaned).name).name.strip()
    if not basename or basename in {".", ".."}:
        return "document.pdf"
    return basename


def validate_pdf_extension(filename: str | None) -> str:
    """Validate that the uploaded filename is present and ends with .pdf."""
    if not filename or not isinstance(filename, str) or not filename.strip():
        raise PDFValidationError("Uploaded file must have a valid .pdf filename.")

    safe_name = sanitize_original_filename(filename)
    if not safe_name.lower().endswith(".pdf"):
        raise PDFValidationError("Invalid file extension. Only PDF files (.pdf) are allowed.")

    return safe_name


def validate_pdf_content(content: bytes, max_size_bytes: int | None = None) -> None:
    """Validate PDF byte length and magic header signature."""
    if not isinstance(content, (bytes, bytearray)) or len(content) == 0:
        raise PDFValidationError("Uploaded PDF file is empty.")

    limit = max_size_bytes if max_size_bytes is not None else get_max_upload_size_bytes()
    if len(content) > limit:
        limit_mb = max(1, round(limit / BYTES_PER_MB))
        raise PDFFileTooLargeError(
            f"PDF file exceeds the maximum allowed size of {limit_mb} MB."
        )

    header_window = bytes(content[:PDF_HEADER_SCAN_LIMIT])
    if PDF_MAGIC_BYTES not in header_window:
        raise PDFValidationError("Invalid PDF content. Uploaded file is not a valid PDF document.")


def _cleanup_file(path: Path) -> None:
    """Best-effort removal of a temporary or failed upload file."""
    try:
        if path.exists():
            path.unlink()
    except OSError:
        logger.warning("Unable to remove temporary PDF file after processing error.")


def save_uploaded_pdf(
    content: bytes,
    document_id: str,
    upload_dir: Path | None = None,
) -> Path:
    """Persist uploaded PDF bytes under a safe server-generated filename."""
    clean_id = validate_document_id(document_id)
    target_dir = upload_dir.resolve() if upload_dir is not None else get_upload_dir()
    target_dir.mkdir(parents=True, exist_ok=True)
    target_path = _resolve_safe_path(target_dir, f"{clean_id}.pdf")

    try:
        target_path.write_bytes(content)
    except OSError as exc:
        logger.error("Failed to save uploaded PDF (%s).", type(exc).__name__)
        raise PDFProcessingError("Failed to store the uploaded PDF file.") from exc

    return target_path


def _format_extracted_text(pages: list[PageText]) -> str:
    """Combine page-wise text into a clean multi-page plain-text representation."""
    sections = []
    for page in pages:
        header = f"--- Page {page.page_number} ---"
        sections.append(f"{header}\n{page.text}" if page.text else header)
    return "\n\n".join(sections).strip()


def extract_pdf_text(
    pdf_bytes: bytes,
    document_id: str,
    original_filename: str,
) -> PDFExtractionResult:
    """Extract page-wise text and word counts from PDF bytes using PyMuPDF."""
    clean_id = validate_document_id(document_id)
    safe_filename = sanitize_original_filename(original_filename)

    try:
        with pymupdf.open(stream=pdf_bytes, filetype="pdf") as document:
            if document.needs_pass:
                raise PDFCorruptedError(
                    "Encrypted or password-protected PDF files are not supported."
                )

            if document.page_count == 0:
                raise PDFCorruptedError("The PDF file contains no pages.")

            pages: list[PageText] = []
            for index, page in enumerate(document, start=1):
                raw_text = page.get_text("text") or ""
                normalized = raw_text.replace("\r\n", "\n").replace("\r", "\n").strip()
                word_count = len(normalized.split()) if normalized else 0
                pages.append(
                    PageText(
                        page_number=index,
                        text=normalized,
                        word_count=word_count,
                    )
                )
    except PDFEngineError:
        raise
    except (pymupdf.FileDataError, pymupdf.EmptyFileError, ValueError, RuntimeError) as exc:
        logger.warning("Failed to parse PDF document (%s).", type(exc).__name__)
        raise PDFCorruptedError("The uploaded PDF file is corrupted or unreadable.") from None
    except Exception as exc:
        logger.error("Unexpected PyMuPDF extraction failure (%s).", type(exc).__name__)
        raise PDFProcessingError() from exc

    total_pages = len(pages)
    total_words = sum(page.word_count for page in pages)

    if total_words == 0:
        raise PDFNoTextError()

    extracted_text = _format_extracted_text(pages)
    return PDFExtractionResult(
        document_id=clean_id,
        original_filename=safe_filename,
        total_pages=total_pages,
        total_words=total_words,
        extracted_text=extracted_text,
        pages=pages,
    )


def save_extracted_text(
    result: PDFExtractionResult,
    output_dir: Path | None = None,
) -> Path:
    """Save extracted PDF text to a UTF-8 .txt file under the safe document ID."""
    clean_id = validate_document_id(result.document_id)
    target_dir = output_dir.resolve() if output_dir is not None else get_output_dir()
    target_dir.mkdir(parents=True, exist_ok=True)
    target_path = _resolve_safe_path(target_dir, f"{clean_id}.txt")

    file_content = (
        f"Original Filename: {result.original_filename}\n"
        f"Total Pages: {result.total_pages}\n"
        f"Total Words: {result.total_words}\n"
        f"{'=' * 40}\n\n"
        f"{result.extracted_text}\n"
    )

    try:
        target_path.write_text(file_content, encoding="utf-8")
    except OSError as exc:
        logger.error("Failed to save extracted text file (%s).", type(exc).__name__)
        raise PDFProcessingError("Failed to generate the extracted text output file.") from exc

    return target_path


def process_pdf_upload(
    filename: str | None,
    content: bytes,
    upload_dir: Path | None = None,
    output_dir: Path | None = None,
    max_size_bytes: int | None = None,
) -> PDFExtractionResult:
    """Validate an uploaded PDF, store it safely, extract text, and save the .txt output."""
    safe_original_name = validate_pdf_extension(filename)
    validate_pdf_content(content, max_size_bytes=max_size_bytes)

    document_id = generate_document_id()
    saved_pdf_path = save_uploaded_pdf(content, document_id, upload_dir=upload_dir)

    try:
        result = extract_pdf_text(
            pdf_bytes=content,
            document_id=document_id,
            original_filename=safe_original_name,
        )
        save_extracted_text(result, output_dir=output_dir)
    except PDFEngineError:
        _cleanup_file(saved_pdf_path)
        raise
    except Exception as exc:
        _cleanup_file(saved_pdf_path)
        logger.error("Unexpected error during PDF upload processing (%s).", type(exc).__name__)
        raise PDFProcessingError() from exc

    return result


def get_extracted_text_file(
    document_id: str,
    output_dir: Path | None = None,
) -> Path:
    """Validate a document ID and return the safe path to its generated .txt file."""
    clean_id = validate_document_id(document_id)
    target_dir = output_dir.resolve() if output_dir is not None else get_output_dir()
    txt_path = _resolve_safe_path(target_dir, f"{clean_id}.txt")

    if not txt_path.exists() or not txt_path.is_file():
        raise PDFNotFoundError()

    return txt_path
