"""API route tests for the AutoFlow AI PDF automation endpoints."""

from pathlib import Path

import pymupdf
import pytest
from fastapi.testclient import TestClient

from backend.main import app
from backend.modules.pdf_engine import generate_document_id
from backend.routes import ai_routes

client = TestClient(app)


def _create_pdf_bytes(page_texts: list[str]) -> bytes:
    """Create a valid PDF document in memory with one page per text item."""
    document = pymupdf.open()
    try:
        for text in page_texts:
            page = document.new_page()
            if text:
                page.insert_text((72, 72), text)
        return document.tobytes()
    finally:
        document.close()


def _configure_temp_storage(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> tuple[Path, Path]:
    """Point PDF upload and output directories to isolated temporary folders."""
    upload_dir = tmp_path / "uploads"
    output_dir = tmp_path / "outputs"
    monkeypatch.setenv("UPLOAD_DIR", str(upload_dir))
    monkeypatch.setenv("OUTPUT_DIR", str(output_dir))
    return upload_dir, output_dir


# --- Regression Checks for Existing Modules ---


def test_root_endpoint_regression() -> None:
    response = client.get("/")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "success"
    assert data["project"] == "AutoFlow AI"


def test_health_endpoint_regression() -> None:
    response = client.get("/api/health")
    assert response.status_code == 200
    assert response.json() == {
        "status": "success",
        "message": "AutoFlow AI backend is running",
    }


def test_ai_endpoints_regression(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ai_routes, "summarize_text", lambda text: "Summary OK")
    monkeypatch.setattr(ai_routes, "generate_content", lambda prompt: "Generated OK")

    sum_response = client.post("/api/ai/summarize", json={"text": "Sample text."})
    assert sum_response.status_code == 200
    assert sum_response.json()["result"] == "Summary OK"

    gen_response = client.post("/api/ai/generate", json={"prompt": "Write a note."})
    assert gen_response.status_code == 200
    assert gen_response.json()["result"] == "Generated OK"


# --- PDF Upload & Extraction Route Tests ---


def test_upload_valid_single_page_pdf(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    upload_dir, output_dir = _configure_temp_storage(monkeypatch, tmp_path)
    pdf_bytes = _create_pdf_bytes(["AutoFlow PDF extraction works cleanly."])

    response = client.post(
        "/api/pdf/upload",
        files={"file": ("sample.pdf", pdf_bytes, "application/pdf")},
    )

    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "success"
    assert data["original_filename"] == "sample.pdf"
    assert data["total_pages"] == 1
    assert data["total_words"] == 5
    assert "AutoFlow PDF extraction works cleanly." in data["extracted_text"]
    assert len(data["page_wise_text"]) == 1
    assert data["page_wise_text"][0]["page_number"] == 1
    assert "message" in data

    # Ensure no filesystem paths are leaked in the JSON response
    serialized = str(data)
    assert str(tmp_path) not in serialized
    assert str(upload_dir) not in serialized
    assert str(output_dir) not in serialized

    # Ensure stored filename is the safe document_id, not sample.pdf
    assert (upload_dir / f"{data['document_id']}.pdf").is_file()
    assert not (upload_dir / "sample.pdf").exists()


def test_upload_multiple_page_pdf(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    _configure_temp_storage(monkeypatch, tmp_path)
    pdf_bytes = _create_pdf_bytes(["First page content", "Second page content", "Third page content"])

    response = client.post(
        "/api/pdf/upload",
        files={"file": ("multi_page.pdf", pdf_bytes, "application/pdf")},
    )

    assert response.status_code == 200
    data = response.json()
    assert data["total_pages"] == 3
    assert data["total_words"] == 9
    assert len(data["page_wise_text"]) == 3
    assert data["page_wise_text"][1]["text"] == "Second page content"


def test_upload_empty_pdf(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    _configure_temp_storage(monkeypatch, tmp_path)

    response = client.post(
        "/api/pdf/upload",
        files={"file": ("empty.pdf", b"", "application/pdf")},
    )

    assert response.status_code == 400
    assert response.json()["status"] == "error"
    assert "empty" in response.json()["message"].lower()


def test_upload_invalid_file_extension(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    _configure_temp_storage(monkeypatch, tmp_path)

    response = client.post(
        "/api/pdf/upload",
        files={"file": ("notes.txt", b"%PDF-1.7\nhello", "text/plain")},
    )

    assert response.status_code == 400
    assert response.json()["status"] == "error"
    assert "extension" in response.json()["message"].lower()


def test_upload_invalid_pdf_content(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    _configure_temp_storage(monkeypatch, tmp_path)

    response = client.post(
        "/api/pdf/upload",
        files={"file": ("fake.pdf", b"Not actually a PDF file.", "application/pdf")},
    )

    assert response.status_code == 400
    assert response.json()["status"] == "error"
    assert "invalid pdf content" in response.json()["message"].lower()


def test_upload_corrupted_pdf(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    _configure_temp_storage(monkeypatch, tmp_path)
    corrupted = b"%PDF-1.7\n%%corrupted content without xref or pages"

    response = client.post(
        "/api/pdf/upload",
        files={"file": ("corrupted.pdf", corrupted, "application/pdf")},
    )

    assert response.status_code == 400
    assert response.json()["status"] == "error"
    assert "corrupted" in response.json()["message"].lower()


def test_upload_pdf_no_extractable_text(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    _configure_temp_storage(monkeypatch, tmp_path)
    blank_pdf = _create_pdf_bytes([""])

    response = client.post(
        "/api/pdf/upload",
        files={"file": ("scanned.pdf", blank_pdf, "application/pdf")},
    )

    assert response.status_code == 422
    data = response.json()
    assert data["status"] == "error"
    assert "ocr is not supported" in data["message"].lower()


def test_upload_pdf_exceeds_size_limit(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    _configure_temp_storage(monkeypatch, tmp_path)
    monkeypatch.setenv("MAX_UPLOAD_SIZE_MB", "1")
    oversize_pdf = b"%PDF-1.7\n" + (b"A" * (1024 * 1024 + 100))

    response = client.post(
        "/api/pdf/upload",
        files={"file": ("large.pdf", oversize_pdf, "application/pdf")},
    )

    assert response.status_code == 413
    assert response.json()["status"] == "error"
    assert "maximum allowed size" in response.json()["message"].lower()


# --- Download Endpoint Tests ---


def test_download_extracted_text_success(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    _configure_temp_storage(monkeypatch, tmp_path)
    pdf_bytes = _create_pdf_bytes(["Downloadable text content."])

    upload_response = client.post(
        "/api/pdf/upload",
        files={"file": ("download_me.pdf", pdf_bytes, "application/pdf")},
    )
    assert upload_response.status_code == 200
    document_id = upload_response.json()["document_id"]

    download_response = client.get(f"/api/pdf/{document_id}/download")

    assert download_response.status_code == 200
    assert "text/plain" in download_response.headers["content-type"]
    assert "attachment" in download_response.headers["content-disposition"]
    assert f"{document_id}.txt" in download_response.headers["content-disposition"]
    assert download_response.headers["x-content-type-options"] == "nosniff"
    assert "Downloadable text content." in download_response.text


@pytest.mark.parametrize("bad_id", ["not-a-valid-id", "..%2Fsecret", "12345.txt", "ZZZZ" * 8])
def test_download_invalid_document_id(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, bad_id: str) -> None:
    _configure_temp_storage(monkeypatch, tmp_path)

    response = client.get(f"/api/pdf/{bad_id}/download")

    assert response.status_code in {400, 404}
    assert response.json()["status"] == "error"


def test_download_nonexistent_document_id(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    _configure_temp_storage(monkeypatch, tmp_path)
    missing_id = generate_document_id()

    response = client.get(f"/api/pdf/{missing_id}/download")

    assert response.status_code == 404
    assert response.json()["status"] == "error"
