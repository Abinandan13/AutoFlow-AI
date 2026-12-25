"""Unit tests for the PyMuPDF PDF automation engine."""

from pathlib import Path

import pymupdf
import pytest

from backend.modules.pdf_engine import (
    PDFCorruptedError,
    PDFFileTooLargeError,
    PDFNoTextError,
    PDFNotFoundError,
    PDFValidationError,
    extract_pdf_text,
    generate_document_id,
    get_extracted_text_file,
    process_pdf_upload,
    sanitize_original_filename,
    validate_document_id,
    validate_pdf_content,
    validate_pdf_extension,
)


def _create_pdf_bytes(page_texts: list[str]) -> bytes:
    """Create a valid PDF document in memory with one page per entry in page_texts."""
    document = pymupdf.open()
    try:
        for text in page_texts:
            page = document.new_page()
            if text:
                page.insert_text((72, 72), text)
        return document.tobytes()
    finally:
        document.close()


# --- Filename & Document ID Security Tests ---


def test_validate_pdf_extension_accepts_pdf() -> None:
    assert validate_pdf_extension("report.pdf") == "report.pdf"
    assert validate_pdf_extension("REPORT.PDF") == "REPORT.PDF"


@pytest.mark.parametrize("bad_name", ["", "   ", "notes.txt", "image.png", "archive.pdf.exe", None])
def test_validate_pdf_extension_rejects_invalid(bad_name: object) -> None:
    with pytest.raises(PDFValidationError):
        validate_pdf_extension(bad_name)  # type: ignore[arg-type]


def test_sanitize_original_filename_strips_traversal_paths() -> None:
    assert sanitize_original_filename("../../etc/passwd.pdf") == "passwd.pdf"
    assert sanitize_original_filename(r"..\..\secret\report.pdf") == "report.pdf"
    assert sanitize_original_filename("report\x00.pdf") == "report.pdf"


def test_validate_document_id_accepts_uuid_hex() -> None:
    doc_id = generate_document_id()
    assert validate_document_id(doc_id) == doc_id


@pytest.mark.parametrize(
    "bad_id",
    [
        "",
        "../secret",
        "..\\secret",
        "12345",
        "ABCDEF0123456789ABCDEF0123456789",
        "a" * 31,
        "a" * 33,
        "a" * 32 + ".txt",
        None,
    ],
)
def test_validate_document_id_rejects_invalid_and_traversal(bad_id: object) -> None:
    with pytest.raises(PDFValidationError, match="Invalid document ID"):
        validate_document_id(bad_id)


# --- Content Validation Tests ---


def test_validate_pdf_content_rejects_empty() -> None:
    with pytest.raises(PDFValidationError, match="empty"):
        validate_pdf_content(b"")


def test_validate_pdf_content_rejects_non_pdf_bytes() -> None:
    with pytest.raises(PDFValidationError, match="Invalid PDF content"):
        validate_pdf_content(b"Just some plain text pretending to be a PDF")


def test_validate_pdf_content_rejects_oversize_file() -> None:
    fake_pdf = b"%PDF-1.7\n" + b"0" * 1024
    with pytest.raises(PDFFileTooLargeError, match="maximum allowed size"):
        validate_pdf_content(fake_pdf, max_size_bytes=512)


# --- Extraction & Processing Tests ---


def test_extract_single_page_pdf() -> None:
    pdf_bytes = _create_pdf_bytes(["Hello AutoFlow PDF module."])
    doc_id = generate_document_id()

    result = extract_pdf_text(pdf_bytes, doc_id, "hello.pdf")

    assert result.document_id == doc_id
    assert result.original_filename == "hello.pdf"
    assert result.total_pages == 1
    assert result.total_words == 4
    assert "Hello AutoFlow PDF module." in result.extracted_text
    assert len(result.pages) == 1
    assert result.pages[0].page_number == 1


def test_extract_multiple_page_pdf() -> None:
    pdf_bytes = _create_pdf_bytes(
        [
            "Page one text here",
            "Page two has more words here",
            "Final page three",
        ]
    )
    doc_id = generate_document_id()

    result = extract_pdf_text(pdf_bytes, doc_id, "multi.pdf")

    assert result.total_pages == 3
    assert result.total_words == 4 + 6 + 3
    assert len(result.pages) == 3
    assert result.pages[0].page_number == 1
    assert result.pages[1].text == "Page two has more words here"
    assert result.pages[2].text == "Final page three"
    assert "--- Page 1 ---" in result.extracted_text
    assert "--- Page 2 ---" in result.extracted_text
    assert "--- Page 3 ---" in result.extracted_text


def test_extract_pdf_with_no_text_raises_gracefully() -> None:
    blank_pdf = _create_pdf_bytes(["", "   "])
    doc_id = generate_document_id()

    with pytest.raises(PDFNoTextError, match="OCR is not supported"):
        extract_pdf_text(blank_pdf, doc_id, "scanned.pdf")


def test_extract_corrupted_pdf_raises_error() -> None:
    corrupted_bytes = b"%PDF-1.7\nThis is definitely corrupted binary garbage"
    doc_id = generate_document_id()

    with pytest.raises(PDFCorruptedError, match="corrupted"):
        extract_pdf_text(corrupted_bytes, doc_id, "broken.pdf")


def test_process_pdf_upload_saves_using_safe_unique_filename(tmp_path: Path) -> None:
    upload_dir = tmp_path / "uploads"
    output_dir = tmp_path / "outputs"
    pdf_bytes = _create_pdf_bytes(["Invoice total 420 dollars"])

    result = process_pdf_upload(
        filename="../../malicious_name.pdf",
        content=pdf_bytes,
        upload_dir=upload_dir,
        output_dir=output_dir,
    )

    # Original filename is sanitized for metadata only
    assert result.original_filename == "malicious_name.pdf"
    # Saved files use server-generated document ID, never original filename
    assert (upload_dir / f"{result.document_id}.pdf").is_file()
    assert not (upload_dir / "malicious_name.pdf").exists()

    txt_path = get_extracted_text_file(result.document_id, output_dir=output_dir)
    assert txt_path.name == f"{result.document_id}.txt"
    txt_content = txt_path.read_text(encoding="utf-8")
    assert "Invoice total 420 dollars" in txt_content


def test_process_pdf_upload_cleans_up_failed_pdf(tmp_path: Path) -> None:
    upload_dir = tmp_path / "uploads"
    output_dir = tmp_path / "outputs"
    blank_pdf = _create_pdf_bytes([""])

    with pytest.raises(PDFNoTextError):
        process_pdf_upload(
            filename="blank.pdf",
            content=blank_pdf,
            upload_dir=upload_dir,
            output_dir=output_dir,
        )

    assert list(upload_dir.glob("*.pdf")) == []
    assert list(output_dir.glob("*.txt")) == []


def test_get_extracted_text_file_missing_raises_not_found(tmp_path: Path) -> None:
    with pytest.raises(PDFNotFoundError):
        get_extracted_text_file(generate_document_id(), output_dir=tmp_path)
