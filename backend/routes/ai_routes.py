"""API routes for AI text summarization and content generation."""

import logging
import time

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from backend.modules.ai_engine import (
    AIEngineError,
    generate_content,
    summarize_text,
)
from backend.modules.history_service import try_record_operation

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/ai", tags=["AI"])


class SummarizeRequest(BaseModel):
    """Request payload for text summarization."""

    text: str = Field(..., description="Long text content to summarize.")


class GenerateRequest(BaseModel):
    """Request payload for AI content generation."""

    prompt: str = Field(..., description="Instruction describing the content to generate.")


class AIResponse(BaseModel):
    """Structured response payload for AI endpoints."""

    status: str
    result: str
    message: str


@router.post("/summarize", response_model=AIResponse, summary="Summarize text with AI")
def summarize_endpoint(payload: SummarizeRequest) -> AIResponse:
    """Summarize the supplied text using the AI processing engine."""
    start = time.perf_counter()
    try:
        summary = summarize_text(payload.text)
    except AIEngineError as exc:
        duration_ms = (time.perf_counter() - start) * 1000
        try_record_operation(
            module="ai",
            operation_type="summarize_text",
            status="failed",
            execution_duration_ms=duration_ms,
            summary=f"Summarization failed (HTTP {exc.status_code})",
        )
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from None
    except Exception:
        duration_ms = (time.perf_counter() - start) * 1000
        try_record_operation(
            module="ai",
            operation_type="summarize_text",
            status="failed",
            execution_duration_ms=duration_ms,
            summary="Summarization failed (HTTP 500)",
        )
        logger.exception("Unexpected error in /api/ai/summarize.")
        raise HTTPException(
            status_code=500,
            detail="An unexpected error occurred while summarizing text.",
        ) from None

    duration_ms = (time.perf_counter() - start) * 1000
    try_record_operation(
        module="ai",
        operation_type="summarize_text",
        status="success",
        execution_duration_ms=duration_ms,
        summary=f"Summarized text ({len(payload.text.split())} input words)",
    )
    return AIResponse(
        status="success",
        result=summary,
        message="Text summarized successfully",
    )


@router.post("/generate", response_model=AIResponse, summary="Generate content with AI")
def generate_endpoint(payload: GenerateRequest) -> AIResponse:
    """Generate content from the supplied prompt using the AI processing engine."""
    start = time.perf_counter()
    try:
        generated = generate_content(payload.prompt)
    except AIEngineError as exc:
        duration_ms = (time.perf_counter() - start) * 1000
        try_record_operation(
            module="ai",
            operation_type="generate_content",
            status="failed",
            execution_duration_ms=duration_ms,
            summary=f"Content generation failed (HTTP {exc.status_code})",
        )
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from None
    except Exception:
        duration_ms = (time.perf_counter() - start) * 1000
        try_record_operation(
            module="ai",
            operation_type="generate_content",
            status="failed",
            execution_duration_ms=duration_ms,
            summary="Content generation failed (HTTP 500)",
        )
        logger.exception("Unexpected error in /api/ai/generate.")
        raise HTTPException(
            status_code=500,
            detail="An unexpected error occurred while generating content.",
        ) from None

    duration_ms = (time.perf_counter() - start) * 1000
    try_record_operation(
        module="ai",
        operation_type="generate_content",
        status="success",
        execution_duration_ms=duration_ms,
        summary=f"Generated content ({len(generated)} chars)",
    )
    return AIResponse(
        status="success",
        result=generated,
        message="Content generated successfully",
    )
