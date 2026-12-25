"""API route tests for persistent automation history and Modules 3-7 integration."""

import io
from pathlib import Path

import openpyxl
import pymupdf
import pytest
from fastapi.testclient import TestClient

from backend.main import app
from backend.models import database
from backend.modules import email_generator
from backend.modules.file_organizer import clear_organization_history
from backend.modules.history_service import create_history_record
from backend.routes import ai_routes

client = TestClient(app)


@pytest.fixture(autouse=True)
def _isolated_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Isolate SQLite DB, uploads, outputs, and file organizer runtime history per test."""
    db_path = tmp_path / "routes_history.db"
    db_url = f"sqlite:///{db_path.as_posix()}"
    monkeypatch.setenv("DATABASE_URL", db_url)
    monkeypatch.setenv("UPLOAD_DIR", str(tmp_path / "uploads"))
    monkeypatch.setenv("OUTPUT_DIR", str(tmp_path / "outputs"))
    monkeypatch.setenv("ORGANIZED_DIR", str(tmp_path / "organized"))
    clear_organization_history()
    database.configure_database(db_url)
    database.init_db()
    yield db_path
    clear_organization_history()
    database.configure_database(None)


def _create_pdf_bytes(text: str) -> bytes:
    doc = pymupdf.open()
    try:
        page = doc.new_page()
        page.insert_text((72, 72), text)
        return doc.tobytes()
    finally:
        doc.close()


def _create_xlsx_bytes() -> bytes:
    wb = openpyxl.Workbook()
    try:
        ws = wb.active
        ws.title = "Sheet1"
        ws.append(["Name", "Value"])
        ws.append(["A", 10])
        buf = io.BytesIO()
        wb.save(buf)
        return buf.getvalue()
    finally:
        wb.close()


# --- History Endpoint Tests ---


def test_list_history_empty() -> None:
    response = client.get("/api/history")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "success"
    assert data["records"] == []
    assert data["total_count"] == 0
    assert data["page"] == 1
    assert data["page_size"] == 20


def test_list_history_filtering_and_pagination() -> None:
    with database.db_session() as session:
        create_history_record(session, module="ai", operation_type="summarize_text", status="success", summary="AI 1")
        create_history_record(session, module="ai", operation_type="generate_content", status="failed", summary="AI 2")
        create_history_record(session, module="pdf", operation_type="extract_pdf", status="success", summary="PDF 1")

    filtered = client.get("/api/history", params={"module": "ai", "status": "failed"})
    assert filtered.status_code == 200
    data = filtered.json()
    assert data["total_count"] == 1
    assert data["records"][0]["summary"] == "AI 2"

    paged = client.get("/api/history", params={"page": 1, "page_size": 2})
    assert paged.status_code == 200
    p_data = paged.json()
    assert p_data["total_count"] == 3
    assert len(p_data["records"]) == 2
    assert p_data["page"] == 1
    assert p_data["page_size"] == 2


def test_get_history_detail_success_missing_and_invalid() -> None:
    with database.db_session() as session:
        rec = create_history_record(
            session,
            module="email",
            operation_type="generate_email",
            status="success",
            summary="Generated email draft (tone: Formal)",
        )

    ok_resp = client.get(f"/api/history/{rec.operation_id}")
    assert ok_resp.status_code == 200
    assert ok_resp.json()["record"]["operation_id"] == rec.operation_id

    missing_resp = client.get("/api/history/11111111-1111-4111-8111-111111111111")
    assert missing_resp.status_code == 404
    assert missing_resp.json()["status"] == "error"

    invalid_resp = client.get("/api/history/not-a-uuid")
    assert invalid_resp.status_code == 400
    assert invalid_resp.json()["status"] == "error"


def test_list_history_rejects_invalid_pagination_and_filters() -> None:
    assert client.get("/api/history", params={"page": 0}).status_code == 422
    assert client.get("/api/history", params={"page_size": 500}).status_code == 422
    assert client.get("/api/history", params={"status": "invalid"}).status_code == 400
    assert client.get("/api/history", params={"start_date": "bad-date"}).status_code == 400


# --- Integration Tests Across Modules 3-7 (No Sensitive Data, No Duplicates) ---


def test_modules_3_to_7_record_single_non_sensitive_history_entry(monkeypatch: pytest.MonkeyPatch) -> None:
    secret_prompt = "TOP SECRET PROMPT 98765"
    secret_email = "PRIVATE CONFIDENTIAL OFFER 55555"

    monkeypatch.setattr(ai_routes, "summarize_text", lambda text: "Short summary output.")
    monkeypatch.setattr(ai_routes, "generate_content", lambda prompt: "Generated output text.")
    monkeypatch.setattr(
        email_generator,
        "process_ai_request",
        lambda instructions, user_input: f"Subject: Offer\n\n{secret_email}",
    )

    # 1. AI Summarize
    assert client.post("/api/ai/summarize", json={"text": secret_prompt}).status_code == 200
    # 2. AI Generate
    assert client.post("/api/ai/generate", json={"prompt": secret_prompt}).status_code == 200
    # 3. PDF Extract
    pdf_resp = client.post(
        "/api/pdf/upload",
        files={"file": ("doc.pdf", _create_pdf_bytes("Hello PDF history"), "application/pdf")},
    )
    assert pdf_resp.status_code == 200
    pdf_id = pdf_resp.json()["document_id"]
    # 4. Excel Analyze
    excel_resp = client.post(
        "/api/excel/upload",
        files={
            "file": (
                "sheet.xlsx",
                _create_xlsx_bytes(),
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )
        },
    )
    assert excel_resp.status_code == 200
    excel_id = excel_resp.json()["document_id"]
    # 5. File Organizer
    assert (
        client.post(
            "/api/files/organize",
            files=[("files", ("note.txt", b"hello file", "text/plain"))],
        ).status_code
        == 200
    )
    # 6. Email Draft Generator
    assert (
        client.post(
            "/api/email/generate",
            json={"description": secret_email, "tone": "Formal"},
        ).status_code
        == 200
    )
    # 7. Also verify a real failed operation is recorded (empty PDF upload -> 400)
    assert (
        client.post(
            "/api/pdf/upload",
            files={"file": ("empty.pdf", b"", "application/pdf")},
        ).status_code
        == 400
    )

    history_resp = client.get("/api/history", params={"page_size": 20})
    assert history_resp.status_code == 200
    data = history_resp.json()
    assert data["total_count"] == 7

    serialized = str(data)
    assert secret_prompt not in serialized
    assert secret_email not in serialized

    op_pairs = {(rec["module"], rec["operation_type"], rec["status"]) for rec in data["records"]}
    assert op_pairs == {
        ("ai", "summarize_text", "success"),
        ("ai", "generate_content", "success"),
        ("pdf", "extract_pdf", "success"),
        ("pdf", "extract_pdf", "failed"),
        ("excel", "analyze_excel", "success"),
        ("files", "organize_files", "success"),
        ("email", "generate_email", "success"),
    }

    # Verify resource IDs were linked for PDF & Excel
    resource_ids = {rec["resource_id"] for rec in data["records"] if rec["resource_id"] is not None}
    assert {pdf_id, excel_id}.issubset(resource_ids)

    # Verify legacy File Organizer history endpoint still works unchanged
    legacy_resp = client.get("/api/files/history")
    assert legacy_resp.status_code == 200
    assert legacy_resp.json()["total_operations"] == 1


def test_lifespan_startup_initializes_database_and_preserves_foundation() -> None:
    with TestClient(app) as lifespan_client:
        assert lifespan_client.get("/").status_code == 200
        assert lifespan_client.get("/api/health").json() == {
            "status": "success",
            "message": "AutoFlow AI backend is running",
        }
        assert lifespan_client.get("/api/history").status_code == 200
