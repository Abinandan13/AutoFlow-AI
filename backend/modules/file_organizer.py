"""Smart file categorization, safe storage, and runtime history for AutoFlow AI."""

import logging
import os
import re
import threading
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath

# Ensure .env is loaded through the existing configuration module
import backend.config  # noqa: F401

logger = logging.getLogger(__name__)

BASE_DIR = Path(__file__).resolve().parent.parent.parent
DEFAULT_OUTPUT_DIR = BASE_DIR / "outputs"
ORGANIZED_SUBDIR_NAME = "organized"
DEFAULT_MAX_UPLOAD_SIZE_MB = 10
BYTES_PER_MB = 1024 * 1024
UPLOAD_CHUNK_SIZE = 1024 * 1024  # 1 MB chunks
MAX_FILES_PER_REQUEST = 50
MAX_FILENAME_LENGTH = 255
SAFE_EXTENSION_PATTERN = re.compile(r"^\.[a-z0-9]{1,16}$")
CONTROL_CHARS_PATTERN = re.compile(r"[\x00-\x1f\x7f]")
WINDOWS_RESERVED_NAMES = {
    "CON",
    "PRN",
    "AUX",
    "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}

FILE_CATEGORIES: dict[str, set[str]] = {
    "Images": {".jpg", ".jpeg", ".png", ".gif", ".webp"},
    "Documents": {".doc", ".docx", ".txt", ".rtf"},
    "PDFs": {".pdf"},
    "Spreadsheets": {".xlsx", ".csv"},
    "Videos": {".mp4", ".avi", ".mkv"},
    "Audio": {".mp3", ".wav"},
    "Archives": {".zip", ".rar", ".7z"},
}
DEFAULT_CATEGORY = "Others"


class FileOrganizerError(Exception):
    """Base exception for file organizer errors with a safe user-facing message."""

    def __init__(self, message: str, status_code: int = 500) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


class FileValidationError(FileOrganizerError):
    """Raised when a filename or uploaded file fails validation."""

    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message, status_code=status_code)


class FileTooLargeError(FileOrganizerError):
    """Raised when an uploaded file exceeds the configured maximum size."""

    def __init__(self, message: str) -> None:
        super().__init__(message, status_code=413)


class FileStorageError(FileOrganizerError):
    """Raised when storing or cleaning up an organized file fails."""

    def __init__(
        self,
        message: str = "An error occurred while organizing the file.",
    ) -> None:
        super().__init__(message, status_code=500)


@dataclass(frozen=True)
class OrganizedFileResult:
    """Result metadata for a single file organization operation."""

    operation_id: str
    timestamp: str
    original_filename: str
    category: str
    stored_filename: str
    file_size: int
    status: str = "organized"


_history_lock = threading.Lock()
_organization_history: list[OrganizedFileResult] = []


def record_history(entry: OrganizedFileResult) -> None:
    """Append a completed organization operation to the in-memory runtime history."""
    with _history_lock:
        _organization_history.append(entry)


def get_organization_history() -> list[OrganizedFileResult]:
    """Return a copy of all organization operations from the current runtime (newest first)."""
    with _history_lock:
        return list(reversed(_organization_history))


def clear_organization_history() -> None:
    """Clear the in-memory runtime history (primarily used by automated tests)."""
    with _history_lock:
        _organization_history.clear()


def get_organized_base_dir() -> Path:
    """Resolve the dedicated directory where categorized folders are created.

    Checks ORGANIZED_DIR first, then falls back to <OUTPUT_DIR>/organized,
    and finally to <project_root>/outputs/organized.
    """
    explicit_dir = os.getenv("ORGANIZED_DIR", "").strip()
    if explicit_dir:
        target = Path(explicit_dir)
        if not target.is_absolute():
            target = BASE_DIR / target
    else:
        raw_output_dir = os.getenv("OUTPUT_DIR", "").strip()
        output_base = Path(raw_output_dir) if raw_output_dir else DEFAULT_OUTPUT_DIR
        if not output_base.is_absolute():
            output_base = BASE_DIR / output_base
        target = output_base / ORGANIZED_SUBDIR_NAME

    resolved = target.resolve()
    try:
        resolved.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        logger.error("Failed to create organized directory (%s).", type(exc).__name__)
        raise FileStorageError("Organization storage directory is unavailable.") from exc
    return resolved


def get_max_upload_size_bytes() -> int:
    """Return the configured maximum upload size per file in bytes."""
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
    """Resolve a path inside base_dir and reject any attempt to escape it."""
    base_resolved = base_dir.resolve()
    candidate = (base_resolved / filename).resolve()
    if candidate.parent != base_resolved or not candidate.is_relative_to(base_resolved):
        raise FileValidationError("Invalid target file path.")
    return candidate


def _resolve_category_dir(base_dir: Path, category: str) -> Path:
    """Resolve and create a validated category subdirectory inside base_dir."""
    valid_categories = set(FILE_CATEGORIES.keys()) | {DEFAULT_CATEGORY}
    if category not in valid_categories:
        raise FileValidationError("Invalid file category.")

    base_resolved = base_dir.resolve()
    category_dir = (base_resolved / category).resolve()
    if category_dir.parent != base_resolved or not category_dir.is_relative_to(base_resolved):
        raise FileValidationError("Invalid category directory path.")

    try:
        category_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        logger.error("Failed to create category directory (%s).", type(exc).__name__)
        raise FileStorageError("Unable to create category folder.") from exc
    return category_dir


def validate_filename(filename: object) -> str:
    """Validate a user-supplied filename and reject traversal or dangerous names."""
    if not isinstance(filename, str):
        raise FileValidationError("Uploaded file must have a valid filename.")

    if not filename or not filename.strip():
        raise FileValidationError("Uploaded file must have a non-empty filename.")

    if CONTROL_CHARS_PATTERN.search(filename):
        raise FileValidationError("Invalid filename: control characters are not allowed.")

    cleaned = filename.strip()
    if len(cleaned) > MAX_FILENAME_LENGTH:
        raise FileValidationError(
            f"Invalid filename: length exceeds {MAX_FILENAME_LENGTH} characters."
        )

    # Explicitly reject directory separators, traversal markers, and drive prefixes
    if "/" in cleaned or "\\" in cleaned or ":" in cleaned or ".." in cleaned:
        raise FileValidationError(
            "Invalid filename: path separators and traversal sequences are not allowed."
        )

    if cleaned in {".", ".."}:
        raise FileValidationError("Invalid filename.")

    stem = PurePosixPath(cleaned).stem.upper()
    if stem in WINDOWS_RESERVED_NAMES:
        raise FileValidationError("Invalid filename: reserved system name is not allowed.")

    return cleaned


def detect_category(filename: str) -> str:
    """Classify a validated filename into its target folder category."""
    extension = PurePosixPath(filename).suffix.lower()
    for category, extensions in FILE_CATEGORIES.items():
        if extension in extensions:
            return category
    return DEFAULT_CATEGORY


def generate_stored_filename(original_filename: str) -> str:
    """Generate a unique internal UUID-based filename with a safe lowercase extension."""
    extension = PurePosixPath(original_filename).suffix.lower()
    safe_ext = extension if SAFE_EXTENSION_PATTERN.fullmatch(extension) else ""
    return f"{uuid.uuid4().hex}{safe_ext}"


def validate_file_content(content: bytes, max_size_bytes: int | None = None) -> None:
    """Validate that uploaded content is non-empty and within the maximum size limit."""
    if not isinstance(content, (bytes, bytearray)) or len(content) == 0:
        raise FileValidationError("Uploaded file is empty.")

    limit = max_size_bytes if max_size_bytes is not None else get_max_upload_size_bytes()
    if len(content) > limit:
        limit_mb = max(1, round(limit / BYTES_PER_MB))
        raise FileTooLargeError(
            f"File exceeds the maximum allowed size of {limit_mb} MB."
        )


def _cleanup_file(path: Path) -> None:
    """Best-effort removal of a partially written file after a storage failure."""
    try:
        if path.exists():
            path.unlink()
    except OSError:
        logger.warning("Unable to remove temporary organized file after failure.")


def _write_file_safely(
    category_dir: Path,
    original_filename: str,
    content: bytes,
) -> tuple[str, Path]:
    """Write bytes atomically without ever overwriting an existing file."""
    for _ in range(5):
        stored_filename = generate_stored_filename(original_filename)
        target_path = _resolve_safe_path(category_dir, stored_filename)
        try:
            # 'xb' ensures atomic exclusive creation so existing files are never overwritten
            with target_path.open("xb") as handle:
                handle.write(content)
            return stored_filename, target_path
        except FileExistsError:
            continue
        except OSError as exc:
            _cleanup_file(target_path)
            logger.error("Failed to write organized file (%s).", type(exc).__name__)
            raise FileStorageError("Failed to save the organized file.") from exc

    raise FileStorageError("Unable to generate a unique filename for the uploaded file.")


def organize_file(
    filename: str | None,
    content: bytes,
    base_dir: Path | None = None,
    max_size_bytes: int | None = None,
    save_history: bool = True,
) -> OrganizedFileResult:
    """Validate, categorize, safely store an uploaded file, and record runtime history."""
    safe_original_name = validate_filename(filename)
    validate_file_content(content, max_size_bytes=max_size_bytes)

    category = detect_category(safe_original_name)
    target_base = base_dir.resolve() if base_dir is not None else get_organized_base_dir()
    category_dir = _resolve_category_dir(target_base, category)

    stored_filename, _ = _write_file_safely(
        category_dir=category_dir,
        original_filename=safe_original_name,
        content=content,
    )

    result = OrganizedFileResult(
        operation_id=str(uuid.uuid4()),
        timestamp=datetime.now(timezone.utc).isoformat(),
        original_filename=safe_original_name,
        category=category,
        stored_filename=stored_filename,
        file_size=len(content),
        status="organized",
    )

    if save_history:
        record_history(result)

    return result
