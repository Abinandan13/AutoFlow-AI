"""API route tests for the AutoFlow AI Smart File Organizer endpoints."""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.main import app
from backend.modules.file_organizer import clear_organization_history

client = TestClient(app)


@pytest.fixture(autouse=True)
def _reset_state(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    clear_organization_history()
    organized_dir = tmp_path / "organized"
    monkeypatch.setenv("ORGANIZED_DIR", str(organized_dir))
    yield organized_dir
    clear_organization_history()


# --- Multi-file Organization Endpoint Tests ---


def test_organize_multiple_files_across_categories(_reset_state: Path) -> None:
    organized_dir = _reset_state
    files = [
        ("files", ("vacation.jpg", b"fake jpeg", "image/jpeg")),
        ("files", ("report.docx", b"fake docx", "application/octet-stream")),
        ("files", ("manual.pdf", b"%PDF-1.7 fake", "application/pdf")),
        ("files", ("sales.csv", b"a,b\n1,2", "text/csv")),
        ("files", ("trailer.mp4", b"fake mp4", "video/mp4")),
        ("files", ("track.mp3", b"fake mp3", "audio/mpeg")),
        ("files", ("archive.7z", b"fake 7z", "application/octet-stream")),
        ("files", ("readme.unknown", b"other data", "application/octet-stream")),
    ]

    response = client.post("/api/files/organize", files=files)

    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "success"
    assert data["total_files"] == 8
    assert data["organized_count"] == 8
    assert data["failed_count"] == 0

    categories_by_name = {item["original_filename"]: item["category"] for item in data["results"]}
    assert categories_by_name == {
        "vacation.jpg": "Images",
        "report.docx": "Documents",
        "manual.pdf": "PDFs",
        "sales.csv": "Spreadsheets",
        "trailer.mp4": "Videos",
        "track.mp3": "Audio",
        "archive.7z": "Archives",
        "readme.unknown": "Others",
    }

    # Verify files exist in their category folders and no internal paths leak
    serialized = str(data)
    assert str(organized_dir) not in serialized
    for item in data["results"]:
        assert item["status"] == "organized"
        assert (organized_dir / item["category"] / item["stored_filename"]).is_file()


def test_organize_duplicate_filenames_route(_reset_state: Path) -> None:
    organized_dir = _reset_state
    files = [
        ("files", ("duplicate.txt", b"content one", "text/plain")),
        ("files", ("duplicate.txt", b"content two", "text/plain")),
    ]

    response = client.post("/api/files/organize", files=files)

    assert response.status_code == 200
    results = response.json()["results"]
    assert len(results) == 2
    assert results[0]["stored_filename"] != results[1]["stored_filename"]
    assert (organized_dir / "Documents" / results[0]["stored_filename"]).read_bytes() == b"content one"
    assert (organized_dir / "Documents" / results[1]["stored_filename"]).read_bytes() == b"content two"


def test_organize_empty_file_single_upload_returns_400() -> None:
    response = client.post(
        "/api/files/organize",
        files=[("files", ("empty.txt", b"", "text/plain"))],
    )

    assert response.status_code == 400
    assert response.json()["status"] == "error"
    assert "empty" in response.json()["message"].lower()


def test_organize_missing_files_payload_returns_422() -> None:
    response = client.post("/api/files/organize")

    assert response.status_code == 422
    assert response.json()["status"] == "error"


def test_organize_path_traversal_filename_rejected(_reset_state: Path) -> None:
    organized_dir = _reset_state
    response = client.post(
        "/api/files/organize",
        files=[("files", ("../../evil.txt", b"bad payload", "text/plain"))],
    )

    assert response.status_code == 400
    assert response.json()["status"] == "error"
    assert "traversal" in response.json()["message"].lower() or "path" in response.json()["message"].lower()
    assert list(organized_dir.rglob("*")) == []


def test_organize_oversized_file_returns_413(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MAX_UPLOAD_SIZE_MB", "1")
    oversized = b"X" * (1024 * 1024 + 128)

    response = client.post(
        "/api/files/organize",
        files=[("files", ("big.bin", oversized, "application/octet-stream"))],
    )

    assert response.status_code == 413
    assert response.json()["status"] == "error"
    assert "maximum allowed size" in response.json()["message"].lower()


def test_organize_partial_success_mixed_batch(_reset_state: Path) -> None:
    files = [
        ("files", ("good.png", b"valid image bytes", "image/png")),
        ("files", ("empty.pdf", b"", "application/pdf")),
        ("files", ("../escape.txt", b"bad name", "text/plain")),
    ]

    response = client.post("/api/files/organize", files=files)

    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "partial_success"
    assert data["total_files"] == 3
    assert data["organized_count"] == 1
    assert data["failed_count"] == 2
    statuses = [item["status"] for item in data["results"]]
    assert statuses == ["organized", "error", "error"]


# --- History Endpoint Tests ---


def test_history_endpoint_initially_empty() -> None:
    response = client.get("/api/files/history")

    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "success"
    assert data["total_operations"] == 0
    assert data["history"] == []


def test_history_endpoint_tracks_organized_operations(_reset_state: Path) -> None:
    organized_dir = _reset_state
    client.post(
        "/api/files/organize",
        files=[
            ("files", ("doc1.pdf", b"%PDF-1.7 one", "application/pdf")),
            ("files", ("pic1.webp", b"webp bytes", "image/webp")),
        ],
    )

    response = client.get("/api/files/history")

    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "success"
    assert data["total_operations"] == 2
    assert len(data["history"]) == 2
    names = {entry["original_filename"] for entry in data["history"]}
    assert names == {"doc1.pdf", "pic1.webp"}
    assert str(organized_dir) not in str(data)


# --- Regression Checks for Modules 1–2 ---


def test_root_and_health_endpoints_still_work() -> None:
    assert client.get("/").status_code == 200
    assert client.get("/api/health").json() == {
        "status": "success",
        "message": "AutoFlow AI backend is running",
    }
