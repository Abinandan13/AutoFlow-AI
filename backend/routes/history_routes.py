"""API routes for querying persistent AutoFlow AI automation history."""

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from backend.models.database import get_db
from backend.modules.history_service import (
    DEFAULT_PAGE,
    DEFAULT_PAGE_SIZE,
    MAX_PAGE_SIZE,
    HistoryError,
    get_history_by_id,
    list_history_records,
)

router = APIRouter(prefix="/api/history", tags=["History"])


class HistoryItemResponse(BaseModel):
    """Structured response model for a single automation history record."""

    operation_id: str
    module: str
    operation_type: str
    status: str
    timestamp: datetime
    execution_duration_ms: float
    resource_id: str | None = None
    summary: str


class HistoryListResponse(BaseModel):
    """Paginated response model for automation history listings."""

    status: str
    records: list[HistoryItemResponse]
    total_count: int
    page: int
    page_size: int
    message: str


class HistoryDetailResponse(BaseModel):
    """Response model for retrieving a single automation history operation."""

    status: str
    record: HistoryItemResponse
    message: str


@router.get("", response_model=HistoryListResponse, summary="List automation history")
def list_history_endpoint(
    module: str | None = Query(default=None, description="Filter by module name (e.g., ai, pdf, excel, files, email)."),
    status: str | None = Query(default=None, description="Filter by status: success or failed."),
    start_date: str | None = Query(default=None, description="Filter records on or after this ISO 8601 date/datetime."),
    end_date: str | None = Query(default=None, description="Filter records on or before this ISO 8601 date/datetime."),
    page: int = Query(default=DEFAULT_PAGE, ge=1, description="Page number (1-indexed)."),
    page_size: int = Query(default=DEFAULT_PAGE_SIZE, ge=1, le=MAX_PAGE_SIZE, description="Records per page (1-100)."),
    db: Session = Depends(get_db),
) -> HistoryListResponse:
    """Retrieve paginated, filterable automation history records."""
    try:
        result = list_history_records(
            db,
            module=module,
            status=status,
            start_date=start_date,
            end_date=end_date,
            page=page,
            page_size=page_size,
        )
    except HistoryError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from None

    return HistoryListResponse(
        status="success",
        records=[
            HistoryItemResponse(
                operation_id=rec.operation_id,
                module=rec.module,
                operation_type=rec.operation_type,
                status=rec.status,
                timestamp=rec.timestamp,
                execution_duration_ms=rec.execution_duration_ms,
                resource_id=rec.resource_id,
                summary=rec.summary,
            )
            for rec in result.records
        ],
        total_count=result.total,
        page=result.page,
        page_size=result.page_size,
        message="Automation history retrieved successfully",
    )


@router.get("/{operation_id}", response_model=HistoryDetailResponse, summary="Get history record by ID")
def get_history_detail_endpoint(
    operation_id: str,
    db: Session = Depends(get_db),
) -> HistoryDetailResponse:
    """Retrieve a single automation history record by its UUID operation ID."""
    try:
        rec = get_history_by_id(db, operation_id)
    except HistoryError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from None

    return HistoryDetailResponse(
        status="success",
        record=HistoryItemResponse(
            operation_id=rec.operation_id,
            module=rec.module,
            operation_type=rec.operation_type,
            status=rec.status,
            timestamp=rec.timestamp,
            execution_duration_ms=rec.execution_duration_ms,
            resource_id=rec.resource_id,
            summary=rec.summary,
        ),
        message="History record retrieved successfully",
    )
