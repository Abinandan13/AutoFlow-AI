"""API routes for Excel upload, data analysis, and report download."""

import logging
import time
from typing import Any

from fastapi import APIRouter, File, HTTPException, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse
from pydantic import BaseModel

from backend.modules.excel_engine import (
    BYTES_PER_MB,
    EXCEL_REPORT_MEDIA_TYPE,
    UPLOAD_CHUNK_SIZE,
    ExcelEngineError,
    ExcelFileTooLargeError,
    get_excel_report_file,
    get_max_upload_size_bytes,
    process_excel_upload,
)
from backend.modules.history_service import try_record_operation

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/excel", tags=["Excel"])


class NumericStatsResponse(BaseModel):
    """Descriptive statistics for a numeric column."""

    count: int
    mean: float | None
    min: int | float | None
    max: int | float | None


class WorksheetAnalysisResponse(BaseModel):
    """Structured analysis payload for a single worksheet."""

    name: str
    total_rows: int
    total_columns: int
    columns: list[str]
    preview: list[dict[str, Any]]
    missing_values: dict[str, int]
    duplicate_rows: int
    numeric_statistics: dict[str, NumericStatsResponse]
    is_empty: bool


class ExcelUploadResponse(BaseModel):
    """Structured response payload returned after Excel upload and analysis."""

    status: str
    document_id: str
    original_filename: str
    total_worksheets: int
    worksheets: list[WorksheetAnalysisResponse]
    report_ready: bool
    message: str


async def _read_upload_with_limit(upload_file: UploadFile, max_bytes: int) -> bytes:
    """Read an uploaded Excel file in chunks while enforcing the maximum byte size."""
    chunks: list[bytes] = []
    total_read = 0

    try:
        while True:
            chunk = await upload_file.read(UPLOAD_CHUNK_SIZE)
            if not chunk:
                break
            total_read += len(chunk)
            if total_read > max_bytes:
                limit_mb = max(1, round(max_bytes / BYTES_PER_MB))
                raise ExcelFileTooLargeError(
                    f"Excel file exceeds the maximum allowed size of {limit_mb} MB."
                )
            chunks.append(chunk)
    finally:
        await upload_file.close()

    return b"".join(chunks)


@router.post("/upload", response_model=ExcelUploadResponse, summary="Upload and analyze Excel workbook")
async def upload_excel_endpoint(file: UploadFile = File(...)) -> ExcelUploadResponse:
    """Upload an .xlsx workbook, analyze all worksheets, and generate a downloadable report."""
    start = time.perf_counter()
    try:
        max_bytes = get_max_upload_size_bytes()
        content = await _read_upload_with_limit(file, max_bytes=max_bytes)
        analysis = await run_in_threadpool(
            process_excel_upload,
            filename=file.filename,
            content=content,
            max_size_bytes=max_bytes,
        )
    except ExcelEngineError as exc:
        duration_ms = (time.perf_counter() - start) * 1000
        try_record_operation(
            module="excel",
            operation_type="analyze_excel",
            status="failed",
            execution_duration_ms=duration_ms,
            summary=f"Excel analysis failed (HTTP {exc.status_code})",
        )
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from None
    except Exception:
        duration_ms = (time.perf_counter() - start) * 1000
        try_record_operation(
            module="excel",
            operation_type="analyze_excel",
            status="failed",
            execution_duration_ms=duration_ms,
            summary="Excel analysis failed (HTTP 500)",
        )
        logger.exception("Unexpected error in /api/excel/upload.")
        raise HTTPException(
            status_code=500,
            detail="An unexpected error occurred while processing the Excel file.",
        ) from None

    duration_ms = (time.perf_counter() - start) * 1000
    try_record_operation(
        module="excel",
        operation_type="analyze_excel",
        status="success",
        execution_duration_ms=duration_ms,
        resource_id=analysis.document_id,
        summary=f"Analyzed {analysis.total_worksheets} worksheet(s)",
    )
    return ExcelUploadResponse(
        status="success",
        document_id=analysis.document_id,
        original_filename=analysis.original_filename,
        total_worksheets=analysis.total_worksheets,
        worksheets=[
            WorksheetAnalysisResponse(
                name=ws.name,
                total_rows=ws.total_rows,
                total_columns=ws.total_columns,
                columns=ws.columns,
                preview=ws.preview,
                missing_values=ws.missing_values,
                duplicate_rows=ws.duplicate_rows,
                numeric_statistics={
                    col: NumericStatsResponse(
                        count=stats.count,
                        mean=stats.mean,
                        min=stats.min,
                        max=stats.max,
                    )
                    for col, stats in ws.numeric_statistics.items()
                },
                is_empty=ws.is_empty,
            )
            for ws in analysis.worksheets
        ],
        report_ready=True,
        message="Excel workbook analyzed and report generated successfully",
    )


@router.get("/{document_id}/download", summary="Download generated Excel analysis report")
def download_excel_report_endpoint(document_id: str) -> FileResponse:
    """Download the generated .xlsx analysis report for a processed workbook."""
    try:
        report_path = get_excel_report_file(document_id)
    except ExcelEngineError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from None
    except Exception:
        logger.exception("Unexpected error in /api/excel/{document_id}/download.")
        raise HTTPException(
            status_code=500,
            detail="An unexpected error occurred while downloading the Excel report.",
        ) from None

    safe_download_name = report_path.name
    return FileResponse(
        path=report_path,
        media_type=EXCEL_REPORT_MEDIA_TYPE,
        filename=safe_download_name,
        headers={"X-Content-Type-Options": "nosniff"},
    )
