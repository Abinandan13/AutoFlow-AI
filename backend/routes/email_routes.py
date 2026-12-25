"""API routes for AI email draft generation."""

import logging
import time

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from backend.modules.ai_engine import AIEngineError
from backend.modules.email_generator import (
    DEFAULT_TONE,
    generate_email_draft,
)
from backend.modules.history_service import try_record_operation

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/email", tags=["Email"])


class EmailDraftRequest(BaseModel):
    """Request payload for generating an email draft."""

    description: str = Field(..., description="Short description of the email to draft.")
    tone: str = Field(
        default=DEFAULT_TONE,
        description="Desired tone: Professional, Formal, Friendly, or Concise.",
    )
    recipient_context: str | None = Field(
        default=None,
        description="Optional context about the recipient.",
    )
    additional_instructions: str | None = Field(
        default=None,
        description="Optional extra guidance or constraints for the draft.",
    )


class EmailDraftResponse(BaseModel):
    """Structured response payload containing the generated email draft."""

    status: str
    subject: str
    body: str
    tone: str
    message: str


@router.post("/generate", response_model=EmailDraftResponse, summary="Generate an email draft")
def generate_email_endpoint(payload: EmailDraftRequest) -> EmailDraftResponse:
    """Generate a structured email subject and body without sending or storing the email."""
    start = time.perf_counter()
    try:
        draft = generate_email_draft(
            description=payload.description,
            tone=payload.tone,
            recipient_context=payload.recipient_context,
            additional_instructions=payload.additional_instructions,
        )
    except AIEngineError as exc:
        duration_ms = (time.perf_counter() - start) * 1000
        try_record_operation(
            module="email",
            operation_type="generate_email",
            status="failed",
            execution_duration_ms=duration_ms,
            summary=f"Email draft generation failed (HTTP {exc.status_code})",
        )
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from None
    except Exception as exc:
        duration_ms = (time.perf_counter() - start) * 1000
        try_record_operation(
            module="email",
            operation_type="generate_email",
            status="failed",
            execution_duration_ms=duration_ms,
            summary="Email draft generation failed (HTTP 500)",
        )
        # Log only the exception type so email content is never persisted in logs
        logger.error("Unexpected error in /api/email/generate (%s).", type(exc).__name__)
        raise HTTPException(
            status_code=500,
            detail="An unexpected error occurred while generating the email draft.",
        ) from None

    duration_ms = (time.perf_counter() - start) * 1000
    try_record_operation(
        module="email",
        operation_type="generate_email",
        status="success",
        execution_duration_ms=duration_ms,
        summary=f"Generated email draft (tone: {draft.tone})",
    )
    return EmailDraftResponse(
        status="success",
        subject=draft.subject,
        body=draft.body,
        tone=draft.tone,
        message="Email draft generated successfully",
    )
