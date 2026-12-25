"""Tests for SQLAlchemy database setup, schema, rollback, and restart persistence."""

from pathlib import Path

import pytest
from sqlalchemy import inspect
from sqlalchemy.exc import IntegrityError

from backend.models import database
from backend.models.history_model import AutomationHistory
from backend.modules.history_service import (
    create_history_record,
    get_history_by_id,
)


@pytest.fixture()
def temp_db_path(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Configure an isolated temporary SQLite database and restore config afterward."""
    db_path = tmp_path / "test_autoflow.db"
    db_url = f"sqlite:///{db_path.as_posix()}"
    monkeypatch.setenv("DATABASE_URL", db_url)
    database.configure_database(db_url)
    database.init_db()
    yield db_path
    database.configure_database(None)


def test_init_db_creates_automation_history_table_and_indexes(temp_db_path: Path) -> None:
    inspector = inspect(database.get_engine())
    assert "automation_history" in inspector.get_table_names()

    column_names = {col["name"] for col in inspector.get_columns("automation_history")}
    assert column_names == {
        "operation_id",
        "module",
        "operation_type",
        "status",
        "timestamp",
        "execution_duration_ms",
        "resource_id",
        "summary",
    }

    index_names = {idx["name"] for idx in inspector.get_indexes("automation_history")}
    assert "ix_automation_history_module_status" in index_names
    assert "ix_automation_history_timestamp" in index_names


def test_init_db_is_idempotent_and_preserves_existing_records(temp_db_path: Path) -> None:
    with database.db_session() as session:
        created = create_history_record(
            session,
            module="pdf",
            operation_type="extract_pdf",
            status="success",
            summary="Extracted 2 page(s)",
        )

    # Calling init_db again must never wipe existing rows
    database.init_db()

    with database.db_session() as session:
        fetched = get_history_by_id(session, created.operation_id)
        assert fetched.operation_id == created.operation_id
        assert fetched.summary == "Extracted 2 page(s)"


def test_history_survives_engine_dispose_and_restart(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    db_path = tmp_path / "restart_persist.db"
    db_url = f"sqlite:///{db_path.as_posix()}"
    monkeypatch.setenv("DATABASE_URL", db_url)

    # Simulate first application run
    engine_1 = database.configure_database(db_url)
    database.init_db()
    with database.db_session() as session:
        saved = create_history_record(
            session,
            module="excel",
            operation_type="analyze_excel",
            status="success",
            execution_duration_ms=42.5,
            resource_id="doc-123",
            summary="Analyzed 3 worksheet(s)",
        )
    engine_1.dispose()

    # Simulate fresh application restart pointing to the same SQLite file
    database.configure_database(db_url)
    database.init_db()
    with database.db_session() as session:
        reloaded = get_history_by_id(session, saved.operation_id)
        assert reloaded.module == "excel"
        assert reloaded.operation_type == "analyze_excel"
        assert reloaded.status == "success"
        assert reloaded.resource_id == "doc-123"
        assert reloaded.summary == "Analyzed 3 worksheet(s)"

    database.configure_database(None)


def test_db_session_rolls_back_failed_transaction(temp_db_path: Path) -> None:
    with pytest.raises(RuntimeError, match="Simulated failure"):
        with database.db_session() as session:
            session.add(
                AutomationHistory(
                    operation_id="11111111-1111-4111-8111-111111111111",
                    module="ai",
                    operation_type="summarize_text",
                    status="success",
                    execution_duration_ms=10.0,
                    summary="Should roll back",
                )
            )
            session.flush()
            raise RuntimeError("Simulated failure")

    with database.db_session() as session:
        remaining = session.get(AutomationHistory, "11111111-1111-4111-8111-111111111111")
        assert remaining is None


def test_status_check_constraint_rejects_invalid_value(temp_db_path: Path) -> None:
    with pytest.raises(IntegrityError):
        with database.db_session() as session:
            session.add(
                AutomationHistory(
                    operation_id="22222222-2222-4222-8222-222222222222",
                    module="ai",
                    operation_type="summarize_text",
                    status="pending",  # violates CHECK constraint
                    execution_duration_ms=1.0,
                    summary="Invalid status",
                )
            )
            session.flush()
