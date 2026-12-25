"""Reusable service layer for creating, filtering, and retrieving automation history."""

import logging
import uuid
from dataclasses import dataclass
from datetime import date, datetime, time, timezone
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from backend.models.database import db_session, init_db
from backend.models.history_model import AutomationHistory

logger = logging.getLogger(__name__)

VALID_STATUSES = {"success", "failed"}
DEFAULT_PAGE = 1
DEFAULT_PAGE_SIZE = 20
MAX_PAGE_SIZE = 100
MAX_SUMMARY_LENGTH = 500
MAX_MODULE_LENGTH = 50
MAX_OPERATION_TYPE_LENGTH = 80
MAX_RESOURCE_ID_LENGTH = 100


class HistoryError(Exception):
    """Base exception for history service errors with a safe user-facing message."""

    def __init__(self, message: str, status_code: int = 500) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


class HistoryValidationError(HistoryError):
    """Raised when history inputs, filters, IDs, or pagination parameters are invalid."""

    def __init__(self, message: str) -> None:
        super().__init__(message, status_code=400)


class HistoryNotFoundError(HistoryError):
    """Raised when a requested operation ID does not exist in history."""

    def __init__(self, message: str = "History record not found.") -> None:
        super().__init__(message, status_code=404)


class HistoryDatabaseError(HistoryError):
    """Raised when a database error occurs while reading or writing history."""

    def __init__(
        self,
        message: str = "A database error occurred while accessing automation history.",
    ) -> None:
        super().__init__(message, status_code=500)


@dataclass(frozen=True)
class HistoryRecord:
    """Immutable view of a persistent automation history entry."""

    operation_id: str
    module: str
    operation_type: str
    status: str
    timestamp: datetime
    execution_duration_ms: float
    resource_id: str | None
    summary: str


@dataclass(frozen=True)
class HistoryPage:
    """Paginated collection of history records and total match count."""

    records: list[HistoryRecord]
    total: int
    page: int
    page_size: int


def _ensure_utc(value: datetime) -> datetime:
    """Ensure timestamps returned from SQLite are timezone-aware UTC datetimes."""
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _to_record(model: AutomationHistory) -> HistoryRecord:
    """Convert an ORM history row into an immutable HistoryRecord."""
    return HistoryRecord(
        operation_id=model.operation_id,
        module=model.module,
        operation_type=model.operation_type,
        status=model.status,
        timestamp=_ensure_utc(model.timestamp),
        execution_duration_ms=round(float(model.execution_duration_ms), 2),
        resource_id=model.resource_id,
        summary=model.summary,
    )


def validate_operation_id(operation_id: object) -> str:
    """Validate that operation_id is a strict canonical UUID string."""
    if not isinstance(operation_id, str):
        raise HistoryValidationError("Invalid operation ID format. Expected a valid UUID.")

    cleaned = operation_id.strip()
    try:
        parsed = uuid.UUID(cleaned)
    except ValueError:
        raise HistoryValidationError("Invalid operation ID format. Expected a valid UUID.") from None

    if str(parsed) != cleaned.lower():
        raise HistoryValidationError("Invalid operation ID format. Expected a valid UUID.")

    return str(parsed)


def validate_status(status: str) -> str:
    """Validate that status is either 'success' or 'failed'."""
    normalized = status.strip().lower()
    if normalized not in VALID_STATUSES:
        raise HistoryValidationError("Invalid status filter. Allowed values are 'success' or 'failed'.")
    return normalized


def validate_pagination(page: int, page_size: int) -> tuple[int, int]:
    """Validate page number and page size boundaries."""
    if isinstance(page, bool) or not isinstance(page, int) or page < 1:
        raise HistoryValidationError("Page must be a positive integer starting at 1.")
    if isinstance(page_size, bool) or not isinstance(page_size, int) or page_size < 1 or page_size > MAX_PAGE_SIZE:
        raise HistoryValidationError(f"Page size must be between 1 and {MAX_PAGE_SIZE}.")
    return page, page_size


def parse_date_filter(value: str | None, *, is_end: bool = False) -> datetime | None:
    """Parse an ISO 8601 date (YYYY-MM-DD) or datetime into a timezone-aware UTC datetime."""
    if value is None or not value.strip():
        return None

    cleaned = value.strip()
    # Handle date-only inputs inclusively
    if len(cleaned) == 10 and "T" not in cleaned and " " not in cleaned:
        try:
            parsed_date = date.fromisoformat(cleaned)
        except ValueError:
            raise HistoryValidationError(
                "Invalid date filter format. Use ISO 8601 format (e.g., 2026-12-25 or 2026-12-25T14:30:00Z)."
            ) from None
        bound_time = time.max if is_end else time.min
        return datetime.combine(parsed_date, bound_time, tzinfo=timezone.utc)

    iso_candidate = cleaned[:-1] + "+00:00" if cleaned.endswith("Z") else cleaned
    try:
        parsed_dt = datetime.fromisoformat(iso_candidate)
    except ValueError:
        raise HistoryValidationError(
            "Invalid date filter format. Use ISO 8601 format (e.g., 2026-12-25 or 2026-12-25T14:30:00Z)."
        ) from None

    return _ensure_utc(parsed_dt)


def _sanitize_text(value: str | None, max_length: int) -> str:
    """Trim and bound string metadata before persisting."""
    if not value:
        return ""
    return value.strip()[:max_length]


def _build_filter_conditions(
    *,
    module: str | None = None,
    status: str | None = None,
    start_date: str | datetime | None = None,
    end_date: str | datetime | None = None,
) -> list[Any]:
    """Build parameterized SQLAlchemy filter conditions from optional query values."""
    conditions: list[Any] = []

    if module is not None and module.strip():
        clean_module = module.strip().lower()
        if len(clean_module) > MAX_MODULE_LENGTH:
            raise HistoryValidationError("Module filter exceeds maximum allowed length.")
        conditions.append(AutomationHistory.module == clean_module)

    if status is not None and status.strip():
        clean_status = validate_status(status)
        conditions.append(AutomationHistory.status == clean_status)

    parsed_start = (
        _ensure_utc(start_date)
        if isinstance(start_date, datetime)
        else parse_date_filter(start_date, is_end=False)
    )
    parsed_end = (
        _ensure_utc(end_date)
        if isinstance(end_date, datetime)
        else parse_date_filter(end_date, is_end=True)
    )

    if parsed_start is not None and parsed_end is not None and parsed_start > parsed_end:
        raise HistoryValidationError("start_date cannot be later than end_date.")

    if parsed_start is not None:
        conditions.append(AutomationHistory.timestamp >= parsed_start)
    if parsed_end is not None:
        conditions.append(AutomationHistory.timestamp <= parsed_end)

    return conditions


def create_history_record(
    session: Session,
    *,
    module: str,
    operation_type: str,
    status: str,
    execution_duration_ms: float = 0.0,
    resource_id: str | None = None,
    summary: str = "",
    operation_id: str | None = None,
    timestamp: datetime | None = None,
) -> HistoryRecord:
    """Insert and return a persistent automation history record."""
    clean_module = _sanitize_text(module, MAX_MODULE_LENGTH).lower()
    clean_op_type = _sanitize_text(operation_type, MAX_OPERATION_TYPE_LENGTH).lower()
    if not clean_module:
        raise HistoryValidationError("Module name cannot be empty.")
    if not clean_op_type:
        raise HistoryValidationError("Operation type cannot be empty.")

    clean_status = validate_status(status)
    clean_id = validate_operation_id(operation_id) if operation_id is not None else str(uuid.uuid4())
    clean_resource_id = _sanitize_text(resource_id, MAX_RESOURCE_ID_LENGTH) or None
    clean_summary = _sanitize_text(summary, MAX_SUMMARY_LENGTH)
    clean_duration = round(max(0.0, float(execution_duration_ms)), 2)
    clean_timestamp = _ensure_utc(timestamp) if timestamp is not None else datetime.now(timezone.utc)

    record = AutomationHistory(
        operation_id=clean_id,
        module=clean_module,
        operation_type=clean_op_type,
        status=clean_status,
        timestamp=clean_timestamp,
        execution_duration_ms=clean_duration,
        resource_id=clean_resource_id,
        summary=clean_summary,
    )

    try:
        session.add(record)
        session.commit()
        session.refresh(record)
    except SQLAlchemyError as exc:
        session.rollback()
        logger.error("Failed to insert automation history record (%s).", type(exc).__name__)
        raise HistoryDatabaseError() from None

    return _to_record(record)


def get_history_by_id(session: Session, operation_id: str) -> HistoryRecord:
    """Retrieve a single automation history record by its canonical UUID."""
    clean_id = validate_operation_id(operation_id)

    try:
        stmt = select(AutomationHistory).where(AutomationHistory.operation_id == clean_id)
        model = session.execute(stmt).scalar_one_or_none()
    except SQLAlchemyError as exc:
        logger.error("Failed to retrieve history record (%s).", type(exc).__name__)
        raise HistoryDatabaseError() from None

    if model is None:
        raise HistoryNotFoundError("No history record found for the given operation ID.")

    return _to_record(model)


def count_history_records(
    session: Session,
    *,
    module: str | None = None,
    status: str | None = None,
    start_date: str | datetime | None = None,
    end_date: str | datetime | None = None,
) -> int:
    """Count total history records matching the supplied filters."""
    conditions = _build_filter_conditions(
        module=module,
        status=status,
        start_date=start_date,
        end_date=end_date,
    )

    try:
        stmt = select(func.count(AutomationHistory.operation_id))
        if conditions:
            stmt = stmt.where(*conditions)
        return int(session.execute(stmt).scalar_one())
    except SQLAlchemyError as exc:
        logger.error("Failed to count history records (%s).", type(exc).__name__)
        raise HistoryDatabaseError() from None


def list_history_records(
    session: Session,
    *,
    module: str | None = None,
    status: str | None = None,
    start_date: str | datetime | None = None,
    end_date: str | datetime | None = None,
    page: int = DEFAULT_PAGE,
    page_size: int = DEFAULT_PAGE_SIZE,
) -> HistoryPage:
    """Retrieve a paginated, filtered list of automation history records (newest first)."""
    valid_page, valid_page_size = validate_pagination(page, page_size)
    conditions = _build_filter_conditions(
        module=module,
        status=status,
        start_date=start_date,
        end_date=end_date,
    )

    try:
        count_stmt = select(func.count(AutomationHistory.operation_id))
        data_stmt = select(AutomationHistory)
        if conditions:
            count_stmt = count_stmt.where(*conditions)
            data_stmt = data_stmt.where(*conditions)

        total = int(session.execute(count_stmt).scalar_one())
        offset = (valid_page - 1) * valid_page_size
        data_stmt = (
            data_stmt.order_by(AutomationHistory.timestamp.desc(), AutomationHistory.operation_id.desc())
            .offset(offset)
            .limit(valid_page_size)
        )
        rows = session.execute(data_stmt).scalars().all()
    except SQLAlchemyError as exc:
        logger.error("Failed to query automation history (%s).", type(exc).__name__)
        raise HistoryDatabaseError() from None

    return HistoryPage(
        records=[_to_record(row) for row in rows],
        total=total,
        page=valid_page,
        page_size=valid_page_size,
    )


def try_record_operation(
    *,
    module: str,
    operation_type: str,
    status: str,
    execution_duration_ms: float = 0.0,
    resource_id: str | None = None,
    summary: str = "",
) -> str | None:
    """Best-effort helper for routes to persist history without breaking the caller."""
    try:
        init_db()
        with db_session() as session:
            record = create_history_record(
                session,
                module=module,
                operation_type=operation_type,
                status=status,
                execution_duration_ms=execution_duration_ms,
                resource_id=resource_id,
                summary=summary,
            )
            return record.operation_id
    except Exception as exc:
        logger.warning("Unable to persist automation history (%s).", type(exc).__name__)
        return None
