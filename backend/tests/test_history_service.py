"""Unit tests for the persistent automation history service."""

from datetime import datetime, timezone
from pathlib import Path

import pytest
from sqlalchemy.exc import SQLAlchemyError

from backend.models import database
from backend.modules import history_service
from backend.modules.history_service import (
    HistoryDatabaseError,
    HistoryNotFoundError,
    HistoryValidationError,
    count_history_records,
    create_history_record,
    get_history_by_id,
    list_history_records,
)


@pytest.fixture()
def db_session(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Yield a clean SQLAlchemy session backed by an isolated temporary SQLite database."""
    db_path = tmp_path / "service_test.db"
    db_url = f"sqlite:///{db_path.as_posix()}"
    monkeypatch.setenv("DATABASE_URL", db_url)
    database.configure_database(db_url)
    database.init_db()
    session = database.get_session_factory()()
    try:
        yield session
    finally:
        session.close()
        database.configure_database(None)


def test_create_and_retrieve_success_and_failed_records(db_session) -> None:
    ok_rec = create_history_record(
        db_session,
        module="ai",
        operation_type="summarize_text",
        status="success",
        execution_duration_ms=125.4,
        summary="Summarized text (20 input words)",
    )
    fail_rec = create_history_record(
        db_session,
        module="pdf",
        operation_type="extract_pdf",
        status="failed",
        execution_duration_ms=8.2,
        summary="PDF extraction failed (HTTP 400)",
    )

    fetched_ok = get_history_by_id(db_session, ok_rec.operation_id)
    assert fetched_ok.status == "success"
    assert fetched_ok.timestamp.tzinfo == timezone.utc
    assert fetched_ok.execution_duration_ms == 125.4

    fetched_fail = get_history_by_id(db_session, fail_rec.operation_id)
    assert fetched_fail.status == "failed"
    assert fetched_fail.module == "pdf"


def test_filter_by_module_status_and_date_range(db_session) -> None:
    d1 = datetime(2026, 12, 20, 10, 0, tzinfo=timezone.utc)
    d2 = datetime(2026, 12, 22, 15, 30, tzinfo=timezone.utc)
    d3 = datetime(2026, 12, 25, 9, 0, tzinfo=timezone.utc)

    create_history_record(db_session, module="ai", operation_type="summarize_text", status="success", timestamp=d1)
    create_history_record(db_session, module="pdf", operation_type="extract_pdf", status="failed", timestamp=d2)
    create_history_record(db_session, module="ai", operation_type="generate_content", status="failed", timestamp=d3)

    ai_page = list_history_records(db_session, module="AI")
    assert ai_page.total == 2
    assert all(rec.module == "ai" for rec in ai_page.records)

    failed_page = list_history_records(db_session, status="failed")
    assert failed_page.total == 2
    assert all(rec.status == "failed" for rec in failed_page.records)

    combo_count = count_history_records(db_session, module="ai", status="failed")
    assert combo_count == 1

    date_page = list_history_records(db_session, start_date="2026-12-21", end_date="2026-12-24")
    assert date_page.total == 1
    assert date_page.records[0].module == "pdf"


def test_pagination_orders_newest_first(db_session) -> None:
    ids = []
    for i in range(5):
        rec = create_history_record(
            db_session,
            module="files",
            operation_type="organize_files",
            status="success",
            timestamp=datetime(2026, 12, 25, 10, i, tzinfo=timezone.utc),
            summary=f"Batch {i}",
        )
        ids.append(rec.operation_id)

    page_1 = list_history_records(db_session, page=1, page_size=2)
    page_2 = list_history_records(db_session, page=2, page_size=2)
    page_3 = list_history_records(db_session, page=3, page_size=2)

    assert page_1.total == 5
    assert [r.operation_id for r in page_1.records] == [ids[4], ids[3]]
    assert [r.operation_id for r in page_2.records] == [ids[2], ids[1]]
    assert [r.operation_id for r in page_3.records] == [ids[0]]


@pytest.mark.parametrize("bad_id", ["", "not-a-uuid", "../etc/passwd", "12345"])
def test_get_history_by_id_rejects_invalid_uuid(db_session, bad_id: str) -> None:
    with pytest.raises(HistoryValidationError):
        get_history_by_id(db_session, bad_id)


def test_get_history_by_id_missing_raises_not_found(db_session) -> None:
    with pytest.raises(HistoryNotFoundError):
        get_history_by_id(db_session, "11111111-1111-4111-8111-111111111111")


def test_invalid_filters_and_pagination_rejected(db_session) -> None:
    with pytest.raises(HistoryValidationError):
        list_history_records(db_session, status="unknown")
    with pytest.raises(HistoryValidationError):
        list_history_records(db_session, start_date="not-a-date")
    with pytest.raises(HistoryValidationError):
        list_history_records(db_session, start_date="2026-12-26", end_date="2026-12-20")
    with pytest.raises(HistoryValidationError):
        list_history_records(db_session, page=0, page_size=10)
    with pytest.raises(HistoryValidationError):
        list_history_records(db_session, page=1, page_size=101)


def test_create_history_record_rolls_back_on_sqlalchemy_error(db_session, monkeypatch: pytest.MonkeyPatch) -> None:
    rolled_back = {"called": False}
    orig_rollback = db_session.rollback

    def track_rollback() -> None:
        rolled_back["called"] = True
        orig_rollback()

    def raise_commit_error() -> None:
        raise SQLAlchemyError("simulated commit failure")

    monkeypatch.setattr(db_session, "rollback", track_rollback)
    monkeypatch.setattr(db_session, "commit", raise_commit_error)

    with pytest.raises(HistoryDatabaseError) as exc_info:
        create_history_record(
            db_session,
            module="ai",
            operation_type="summarize_text",
            status="success",
        )

    assert rolled_back["called"] is True
    assert "simulated commit failure" not in exc_info.value.message
