"""API routes for Smart File Organizer upload and runtime history."""

import logging
import time

from fastapi import APIRouter, File, HTTPException, UploadFile
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel

from backend.modules.file_organizer import (
    BYTES_PER_MB,
    MAX_FILES_PER_REQUEST,
    UPLOAD_CHUNK_SIZE,
    FileOrganizerError,
    FileTooLargeError,
    get_max_upload_size_bytes,
    get_organization_history,
    organize_file,
)
from backend.modules.history_service import try_record_operation

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/files", tags=["Files"])


class OrganizedFileItemResponse(BaseModel):
    """Per-file outcome returned by the organize endpoint."""

    original_filename: str
    category: str | None = None
    stored_filename: str | None = None
    file_size: int | None = None
    status: str
    message: str


class OrganizeFilesResponse(BaseModel):
    """Structured response payload for multi-file organization requests."""

    status: str
    total_files: int
    organized_count: int
    failed_count: int
    results: list[OrganizedFileItemResponse]
    message: str


class HistoryEntryResponse(BaseModel):
    """Single runtime file organization history entry."""

    operation_id: str
    timestamp: str
    original_filename: str
    category: str
    stored_filename: str
    file_size: int
    status: str


class OrganizationHistoryResponse(BaseModel):
    """Structured response payload for runtime organization history."""

    status: str
    total_operations: int
    history: list[HistoryEntryResponse]
    message: str


async def _read_upload_with_limit(upload_file: UploadFile, max_bytes: int) -> bytes:
    """Read an uploaded file in chunks while enforcing the maximum byte size."""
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
                raise FileTooLargeError(
                    f"File exceeds the maximum allowed size of {limit_mb} MB."
                )
            chunks.append(chunk)
    finally:
        await upload_file.close()

    return b"".join(chunks)


@router.post("/organize", response_model=OrganizeFilesResponse, summary="Upload and organize multiple files")
async def organize_files_endpoint(files: list[UploadFile] = File(...)) -> OrganizeFilesResponse:
    """Accept one or more uploaded files and organize them into category folders."""
    if not files:
        raise HTTPException(status_code=400, detail="No files were provided for organization.")

    if len(files) > MAX_FILES_PER_REQUEST:
        raise HTTPException(
            status_code=400,
            detail=f"A maximum of {MAX_FILES_PER_REQUEST} files can be uploaded per request.",
        )

    start = time.perf_counter()
    max_bytes = get_max_upload_size_bytes()
    results: list[OrganizedFileItemResponse] = []
    organized_count = 0
    failed_count = 0
    last_error_status = 400
    all_too_large = True

    for upload_file in files:
        display_name = upload_file.filename if upload_file.filename else "unnamed"
        try:
            content = await _read_upload_with_limit(upload_file, max_bytes=max_bytes)
            organized = await run_in_threadpool(
                organize_file,
                filename=upload_file.filename,
                content=content,
                max_size_bytes=max_bytes,
            )
            organized_count += 1
            all_too_large = False
            results.append(
                OrganizedFileItemResponse(
                    original_filename=organized.original_filename,
                    category=organized.category,
                    stored_filename=organized.stored_filename,
                    file_size=organized.file_size,
                    status="organized",
                    message="File organized successfully",
                )
            )
        except FileOrganizerError as exc:
            failed_count += 1
            last_error_status = exc.status_code
            if exc.status_code != 413:
                all_too_large = False
            results.append(
                OrganizedFileItemResponse(
                    original_filename=display_name,
                    status="error",
                    message=exc.message,
                )
            )
        except Exception:
            await upload_file.close()
            failed_count += 1
            last_error_status = 500
            all_too_large = False
            logger.exception("Unexpected error while organizing an uploaded file.")
            results.append(
                OrganizedFileItemResponse(
                    original_filename=display_name,
                    status="error",
                    message="An unexpected error occurred while processing this file.",
                )
            )

    duration_ms = (time.perf_counter() - start) * 1000
    if organized_count == 0:
        if len(results) == 1:
            try_record_operation(
                module="files",
                operation_type="organize_files",
                status="failed",
                execution_duration_ms=duration_ms,
                summary=f"File organization failed (HTTP {last_error_status})",
            )
            raise HTTPException(status_code=last_error_status, detail=results[0].message)
        error_code = 413 if all_too_large else 400
        try_record_operation(
            module="files",
            operation_type="organize_files",
            status="failed",
            execution_duration_ms=duration_ms,
            summary=f"File organization failed ({failed_count} file(s), HTTP {error_code})",
        )
        raise HTTPException(
            status_code=error_code,
            detail=f"All {failed_count} uploaded file(s) failed validation or organization.",
        )

    try_record_operation(
        module="files",
        operation_type="organize_files",
        status="success",
        execution_duration_ms=duration_ms,
        summary=(
            f"Organized {organized_count} file(s)"
            if failed_count == 0
            else f"Organized {organized_count} file(s), {failed_count} failed"
        ),
    )

    overall_status = "success" if failed_count == 0 else "partial_success"
    summary_message = (
        f"{organized_count} file(s) organized successfully"
        if failed_count == 0
        else f"{organized_count} file(s) organized and {failed_count} failed"
    )

    return OrganizeFilesResponse(
        status=overall_status,
        total_files=len(files),
        organized_count=organized_count,
        failed_count=failed_count,
        results=results,
        message=summary_message,
    )


@router.get("/history", response_model=OrganizationHistoryResponse, summary="Get file organization history")
def get_history_endpoint() -> OrganizationHistoryResponse:
    """Return file organization operations performed during the current application runtime."""
    entries = get_organization_history()
    return OrganizationHistoryResponse(
        status="success",
        total_operations=len(entries),
        history=[
            HistoryEntryResponse(
                operation_id=entry.operation_id,
                timestamp=entry.timestamp,
                original_filename=entry.original_filename,
                category=entry.category,
                stored_filename=entry.stored_filename,
                file_size=entry.file_size,
                status=entry.status,
            )
            for entry in entries
        ],
        message="Organization history retrieved successfully",
    )
