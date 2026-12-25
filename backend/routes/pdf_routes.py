"""API routes for PDF upload, text extraction, and text file download."""

import logging
import time

from fastapi import APIRouter, File, HTTPException, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse
from pydantic import BaseModel

from backend.modules.history_service import try_record_operation
from backend.modules.pdf_engine import (
    BYTES_PER_MB,
    UPLOAD_CHUNK_SIZE,
    PDFEngineError,
    PDFFileTooLargeError,
    get_extracted_text_file,
    get_max_upload_size_bytes,
    process_pdf_upload,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/pdf", tags=["PDF"])


class PageTextResponse(BaseModel):
    """Extracted text payload for a single PDF page."""

    page_number: int
    text: str
    word_count: int


class PDFUploadResponse(BaseModel):
    """Structured response payload returned after PDF upload and extraction."""

    status: str
    document_id: str
    original_filename: str
    total_pages: int
    total_words: int
    extracted_text: str
    page_wise_text: list[PageTextResponse]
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
                raise PDFFileTooLargeError(
                    f"PDF file exceeds the maximum allowed size of {limit_mb} MB."
                )
            chunks.append(chunk)
    finally:
        await upload_file.close()

    return b"".join(chunks)


@router.post("/upload", response_model=PDFUploadResponse, summary="Upload PDF and extract text")
async def upload_pdf_endpoint(file: UploadFile = File(...)) -> PDFUploadResponse:
    """Accept a PDF upload, extract text from every page, and store a downloadable .txt output."""
    start = time.perf_counter()
    try:
        max_bytes = get_max_upload_size_bytes()
        content = await _read_upload_with_limit(file, max_bytes=max_bytes)
        result = await run_in_threadpool(
            process_pdf_upload,
            filename=file.filename,
            content=content,
            max_size_bytes=max_bytes,
        )
    except PDFEngineError as exc:
        duration_ms = (time.perf_counter() - start) * 1000
        try_record_operation(
            module="pdf",
            operation_type="extract_pdf",
            status="failed",
            execution_duration_ms=duration_ms,
            summary=f"PDF extraction failed (HTTP {exc.status_code})",
        )
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from None
    except Exception:
        duration_ms = (time.perf_counter() - start) * 1000
        try_record_operation(
            module="pdf",
            operation_type="extract_pdf",
            status="failed",
            execution_duration_ms=duration_ms,
            summary="PDF extraction failed (HTTP 500)",
        )
        logger.exception("Unexpected error in /api/pdf/upload.")
        raise HTTPException(
            status_code=500,
            detail="An unexpected error occurred while processing the PDF file.",
        ) from None

    duration_ms = (time.perf_counter() - start) * 1000
    try_record_operation(
        module="pdf",
        operation_type="extract_pdf",
        status="success",
        execution_duration_ms=duration_ms,
        resource_id=result.document_id,
        summary=f"Extracted {result.total_pages} page(s), {result.total_words} word(s)",
    )
    return PDFUploadResponse(
        status="success",
        document_id=result.document_id,
        original_filename=result.original_filename,
        total_pages=result.total_pages,
        total_words=result.total_words,
        extracted_text=result.extracted_text,
        page_wise_text=[
            PageTextResponse(
                page_number=page.page_number,
                text=page.text,
                word_count=page.word_count,
            )
            for page in result.pages
        ],
        message="PDF uploaded and text extracted successfully",
    )


@router.get("/{document_id}/download", summary="Download extracted PDF text")
def download_extracted_text_endpoint(document_id: str) -> FileResponse:
    """Return the extracted .txt file for a processed PDF document as a download."""
    try:
        txt_path = get_extracted_text_file(document_id)
    except PDFEngineError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from None
    except Exception:
        logger.exception("Unexpected error in /api/pdf/{document_id}/download.")
        raise HTTPException(
            status_code=500,
            detail="An unexpected error occurred while downloading the extracted text.",
        ) from None

    safe_download_name = f"{txt_path.stem}.txt"
    return FileResponse(
        path=txt_path,
        media_type="text/plain; charset=utf-8",
        filename=safe_download_name,
        headers={"X-Content-Type-Options": "nosniff"},
    )
