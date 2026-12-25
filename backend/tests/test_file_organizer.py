"""Unit tests for the Smart File Organizer module."""

from pathlib import Path

import pytest

from backend.modules.file_organizer import (
    FileTooLargeError,
    FileValidationError,
    clear_organization_history,
    detect_category,
    get_organization_history,
    organize_file,
    validate_file_content,
    validate_filename,
)


@pytest.fixture(autouse=True)
def _reset_history() -> None:
    clear_organization_history()
    yield
    clear_organization_history()


# --- Category Detection Tests ---


@pytest.mark.parametrize(
    ("filename", "expected_category"),
    [
        ("photo.jpg", "Images"),
        ("banner.JPEG", "Images"),
        ("icon.png", "Images"),
        ("anim.gif", "Images"),
        ("hero.webp", "Images"),
        ("resume.doc", "Documents"),
        ("report.docx", "Documents"),
        ("notes.txt", "Documents"),
        ("memo.rtf", "Documents"),
        ("invoice.pdf", "PDFs"),
        ("budget.xlsx", "Spreadsheets"),
        ("data.csv", "Spreadsheets"),
        ("clip.mp4", "Videos"),
        ("movie.avi", "Videos"),
        ("lecture.mkv", "Videos"),
        ("song.mp3", "Audio"),
        ("sound.wav", "Audio"),
        ("backup.zip", "Archives"),
        ("pack.rar", "Archives"),
        ("bundle.7z", "Archives"),
        ("script.py", "Others"),
        ("unknown.xyz", "Others"),
        ("noextension", "Others"),
    ],
)
def test_detect_category_all_supported_and_others(filename: str, expected_category: str) -> None:
    assert detect_category(filename) == expected_category


# --- Filename & Content Validation Tests ---


@pytest.mark.parametrize(
    "bad_name",
    [
        "",
        "   ",
        None,
        ".",
        "..",
        "../secret.txt",
        r"..\..\windows\system32\cmd.exe",
        "folder/file.png",
        r"folder\file.png",
        "C:file.txt",
        "bad\x00name.pdf",
        "CON.txt",
        "nul.pdf",
        "a" * 260 + ".txt",
    ],
)
def test_validate_filename_rejects_invalid_and_traversal(bad_name: object) -> None:
    with pytest.raises(FileValidationError):
        validate_filename(bad_name)


def test_validate_file_content_rejects_empty() -> None:
    with pytest.raises(FileValidationError, match="empty"):
        validate_file_content(b"")


def test_validate_file_content_rejects_oversize() -> None:
    with pytest.raises(FileTooLargeError, match="maximum allowed size"):
        validate_file_content(b"A" * 2048, max_size_bytes=1024)


# --- Organization & Duplicate Handling Tests ---


def test_organize_file_creates_category_folder_and_unique_name(tmp_path: Path) -> None:
    result = organize_file(
        filename="quarterly_report.pdf",
        content=b"%PDF-1.7 sample content",
        base_dir=tmp_path,
    )

    assert result.original_filename == "quarterly_report.pdf"
    assert result.category == "PDFs"
    assert result.status == "organized"
    assert result.file_size == len(b"%PDF-1.7 sample content")
    assert result.stored_filename.endswith(".pdf")
    assert result.stored_filename != "quarterly_report.pdf"

    stored_path = tmp_path / "PDFs" / result.stored_filename
    assert stored_path.is_file()
    assert stored_path.read_bytes() == b"%PDF-1.7 sample content"
    assert not (tmp_path / "PDFs" / "quarterly_report.pdf").exists()


def test_organize_duplicate_filenames_never_overwrite(tmp_path: Path) -> None:
    first = organize_file("notes.txt", b"first version", base_dir=tmp_path)
    second = organize_file("notes.txt", b"second version", base_dir=tmp_path)

    assert first.stored_filename != second.stored_filename
    assert (tmp_path / "Documents" / first.stored_filename).read_bytes() == b"first version"
    assert (tmp_path / "Documents" / second.stored_filename).read_bytes() == b"second version"

    history = get_organization_history()
    assert len(history) == 2
    assert history[0].operation_id == second.operation_id
    assert history[1].operation_id == first.operation_id


def test_organize_file_does_not_delete_external_source_file(tmp_path: Path) -> None:
    source_file = tmp_path / "original_user_file.txt"
    source_file.write_bytes(b"keep original intact")
    organized_dir = tmp_path / "organized"

    result = organize_file(
        filename=source_file.name,
        content=source_file.read_bytes(),
        base_dir=organized_dir,
    )

    assert source_file.is_file()
    assert source_file.read_bytes() == b"keep original intact"
    assert (organized_dir / "Documents" / result.stored_filename).is_file()


def test_organize_file_cleans_up_on_write_failure(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from backend.modules import file_organizer

    def failing_open(self: Path, mode: str = "r", *args: object, **kwargs: object) -> object:
        raise OSError("Simulated disk failure")

    monkeypatch.setattr(Path, "open", failing_open)

    with pytest.raises(file_organizer.FileStorageError):
        organize_file("fail.txt", b"some bytes", base_dir=tmp_path)

    assert get_organization_history() == []
    assert list((tmp_path / "Documents").glob("*")) == []
