"""API route tests for the AutoFlow AI Excel automation endpoints."""

import io
import uuid
import zipfile
from pathlib import Path
from typing import Any

import openpyxl
import pytest
from fastapi.testclient import TestClient

from backend.main import app
from backend.modules.excel_engine import EXCEL_REPORT_MEDIA_TYPE, generate_document_id

client = TestClient(app)


def _create_xlsx_bytes(sheets: dict[str, list[list[Any]]]) -> bytes:
    """Create a valid in-memory .xlsx workbook from sheet names and row lists."""
    workbook = openpyxl.Workbook()
    try:
        first_sheet = True
        for name, rows in sheets.items():
            if first_sheet:
                ws = workbook.active
                ws.title = name
                first_sheet = False
            else:
                ws = workbook.create_sheet(title=name)
            for row in rows:
                ws.append(row)

        buffer = io.BytesIO()
        workbook.save(buffer)
        return buffer.getvalue()
    finally:
        workbook.close()


def _configure_temp_storage(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> tuple[Path, Path]:
    """Redirect Excel upload and output directories to isolated temporary folders."""
    upload_dir = tmp_path / "uploads"
    output_dir = tmp_path / "outputs"
    monkeypatch.setenv("UPLOAD_DIR", str(upload_dir))
    monkeypatch.setenv("OUTPUT_DIR", str(output_dir))
    return upload_dir, output_dir


# --- Upload & Analysis Endpoint Tests ---


def test_upload_valid_excel_workbook(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    upload_dir, output_dir = _configure_temp_storage(monkeypatch, tmp_path)
    rows = [["Item", "Qty", "Price", "Note"]]
    for i in range(12):
        rows.append([f"P-{i}", i + 1, (i + 1) * 5.0, "ok" if i % 3 != 0 else None])
    rows.append(["P-0", 1, 5.0, None])  # duplicate row

    xlsx_bytes = _create_xlsx_bytes(
        {
            "Inventory": rows,
            "SummaryEmpty": [],
        }
    )

    response = client.post(
        "/api/excel/upload",
        files={"file": ("inventory.xlsx", xlsx_bytes, EXCEL_REPORT_MEDIA_TYPE)},
    )

    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "success"
    assert data["original_filename"] == "inventory.xlsx"
    assert data["total_worksheets"] == 2
    assert data["report_ready"] is True
    uuid.UUID(data["document_id"])  # valid UUID

    inv = data["worksheets"][0]
    assert inv["name"] == "Inventory"
    assert inv["total_rows"] == 13
    assert inv["total_columns"] == 4
    assert len(inv["preview"]) == 10
    assert inv["duplicate_rows"] == 1
    assert inv["missing_values"]["Note"] == 5
    assert inv["numeric_statistics"]["Qty"]["count"] == 13
    assert inv["numeric_statistics"]["Qty"]["min"] == 1
    assert inv["numeric_statistics"]["Qty"]["max"] == 12

    empty_ws = data["worksheets"][1]
    assert empty_ws["name"] == "SummaryEmpty"
    assert empty_ws["is_empty"] is True

    # Verify no internal filesystem paths are exposed
    serialized = str(data)
    assert str(tmp_path) not in serialized
    assert str(upload_dir) not in serialized
    assert str(output_dir) not in serialized

    # Verify UUID filename used on disk, never original filename
    assert (upload_dir / f"{data['document_id']}.xlsx").is_file()
    assert not (upload_dir / "inventory.xlsx").exists()


def test_upload_empty_excel_file(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    _configure_temp_storage(monkeypatch, tmp_path)

    response = client.post(
        "/api/excel/upload",
        files={"file": ("empty.xlsx", b"", EXCEL_REPORT_MEDIA_TYPE)},
    )

    assert response.status_code == 400
    assert response.json()["status"] == "error"
    assert "empty" in response.json()["message"].lower()


def test_upload_corrupted_excel_file(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    _configure_temp_storage(monkeypatch, tmp_path)

    response = client.post(
        "/api/excel/upload",
        files={"file": ("broken.xlsx", b"corrupted binary content", EXCEL_REPORT_MEDIA_TYPE)},
    )

    assert response.status_code == 400
    assert response.json()["status"] == "error"
    assert "corrupted" in response.json()["message"].lower()


def test_upload_fake_zip_with_xlsx_extension(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    _configure_temp_storage(monkeypatch, tmp_path)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as archive:
        archive.writestr("notes.txt", "not a workbook")

    response = client.post(
        "/api/excel/upload",
        files={"file": ("fake.xlsx", buf.getvalue(), EXCEL_REPORT_MEDIA_TYPE)},
    )

    assert response.status_code == 400
    assert response.json()["status"] == "error"


@pytest.mark.parametrize("bad_name", ["data.csv", "old.xls", "macro.xlsm", "report.pdf"])
def test_upload_invalid_file_extension(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, bad_name: str) -> None:
    _configure_temp_storage(monkeypatch, tmp_path)

    response = client.post(
        "/api/excel/upload",
        files={"file": (bad_name, b"some data", "application/octet-stream")},
    )

    assert response.status_code == 400
    assert response.json()["status"] == "error"
    assert "extension" in response.json()["message"].lower()


def test_upload_excel_exceeds_size_limit(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    _configure_temp_storage(monkeypatch, tmp_path)
    monkeypatch.setenv("MAX_UPLOAD_SIZE_MB", "1")
    oversize_payload = b"PK\x03\x04" + (b"0" * (1024 * 1024 + 256))

    response = client.post(
        "/api/excel/upload",
        files={"file": ("huge.xlsx", oversize_payload, EXCEL_REPORT_MEDIA_TYPE)},
    )

    assert response.status_code == 413
    assert response.json()["status"] == "error"
    assert "maximum allowed size" in response.json()["message"].lower()


# --- Download Endpoint Tests ---


def test_download_generated_excel_report(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    _configure_temp_storage(monkeypatch, tmp_path)
    xlsx_bytes = _create_xlsx_bytes(
        {
            "Sheet1": [
                ["Name", "Score"],
                ["Alice", 90],
                ["Bob", 80],
            ]
        }
    )

    upload_resp = client.post(
        "/api/excel/upload",
        files={"file": ("scores.xlsx", xlsx_bytes, EXCEL_REPORT_MEDIA_TYPE)},
    )
    assert upload_resp.status_code == 200
    document_id = upload_resp.json()["document_id"]

    download_resp = client.get(f"/api/excel/{document_id}/download")

    assert download_resp.status_code == 200
    assert EXCEL_REPORT_MEDIA_TYPE in download_resp.headers["content-type"]
    assert "attachment" in download_resp.headers["content-disposition"]
    assert f"{document_id}_report.xlsx" in download_resp.headers["content-disposition"]
    assert download_resp.headers["x-content-type-options"] == "nosniff"

    report_wb = openpyxl.load_workbook(io.BytesIO(download_resp.content), data_only=True)
    try:
        assert "Workbook Summary" in report_wb.sheetnames
        assert "Numeric Statistics" in report_wb.sheetnames
        assert "Missing Values" in report_wb.sheetnames
        assert "Duplicate Rows" in report_wb.sheetnames
    finally:
        report_wb.close()


@pytest.mark.parametrize("bad_id", ["not-a-uuid", "..%2Fsecret", "12345.xlsx", "abc"])
def test_download_invalid_document_id(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, bad_id: str) -> None:
    _configure_temp_storage(monkeypatch, tmp_path)

    response = client.get(f"/api/excel/{bad_id}/download")

    assert response.status_code in {400, 404}
    assert response.json()["status"] == "error"


def test_download_missing_report(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    _configure_temp_storage(monkeypatch, tmp_path)
    missing_id = generate_document_id()

    response = client.get(f"/api/excel/{missing_id}/download")

    assert response.status_code == 404
    assert response.json()["status"] == "error"
