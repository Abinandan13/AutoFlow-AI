"""Email draft generator reusing the AutoFlow AI processing engine (Module 3)."""

import re
from dataclasses import dataclass

from backend.modules.ai_engine import (
    AIResponseError,
    AIValidationError,
    process_ai_request,
)
from backend.modules.prompt_processor import (
    PromptValidationError,
    normalize_text,
    validate_text,
)

SUPPORTED_TONES: dict[str, str] = {
    "professional": "Professional",
    "formal": "Formal",
    "friendly": "Friendly",
    "concise": "Concise",
}
DEFAULT_TONE = "Professional"

MAX_DESCRIPTION_LENGTH = 2_000
MAX_RECIPIENT_CONTEXT_LENGTH = 500
MAX_ADDITIONAL_INSTRUCTIONS_LENGTH = 1_000

SUBJECT_LINE_PATTERN = re.compile(
    r"^(?:\*\*subject:\*\*|\*\*subject\*\*\s*:|subject\s*:)\s*(.*)$",
    re.IGNORECASE,
)
BODY_LABEL_PATTERN = re.compile(
    r"^(?:\*\*body:\*\*|\*\*body\*\*\s*:|body\s*:)\s*",
    re.IGNORECASE,
)

BASE_EMAIL_INSTRUCTIONS = (
    "You are an intelligent email drafting assistant for AutoFlow AI. "
    "Generate a draft email only; do not claim to send it. "
    "Do NOT invent personal details, names, dates, times, amounts, links, promises, or commitments "
    "that were not provided by the user. "
    "When essential information is missing, use clear bracketed placeholders such as "
    "[Recipient Name], [Date], [Time], [Project Name], or [Your Name]. "
    "Respond strictly in this plain-text format:\n"
    "Subject: <email subject line>\n\n"
    "<email body>"
)

TONE_GUIDANCE: dict[str, str] = {
    "Professional": "Use a polite, clear, and business-appropriate tone.",
    "Formal": "Use a respectful, polished, and formal tone suitable for official communication.",
    "Friendly": "Use a warm, approachable, and courteous tone while remaining respectful.",
    "Concise": "Use a brief, direct, and to-the-point tone without unnecessary filler.",
}


@dataclass(frozen=True)
class EmailDraftResult:
    """Structured result containing a generated email draft."""

    subject: str
    body: str
    tone: str


def validate_tone(tone: object) -> str:
    """Validate and normalize the requested email tone."""
    if tone is None:
        return DEFAULT_TONE

    if not isinstance(tone, str):
        raise AIValidationError("Tone must be a valid string.")

    cleaned = tone.strip().lower()
    if not cleaned:
        return DEFAULT_TONE

    normalized = SUPPORTED_TONES.get(cleaned)
    if normalized is None:
        valid_list = ", ".join(SUPPORTED_TONES.values())
        raise AIValidationError(f"Unsupported tone. Choose one of: {valid_list}.")

    return normalized


def _validate_optional_field(value: object, field_name: str, max_length: int) -> str | None:
    """Validate an optional text field, returning None if omitted or blank."""
    if value is None:
        return None

    if not isinstance(value, str):
        raise AIValidationError(f"{field_name} must be a valid string.")

    cleaned = normalize_text(value)
    if not cleaned:
        return None

    if len(cleaned) > max_length:
        raise AIValidationError(
            f"{field_name} exceeds the maximum allowed length of {max_length} characters."
        )

    return cleaned


def prepare_email_prompts(
    description: object,
    tone: object = DEFAULT_TONE,
    recipient_context: object = None,
    additional_instructions: object = None,
) -> tuple[str, str, str]:
    """Validate inputs and construct (instructions, user_input, normalized_tone)."""
    try:
        clean_description = validate_text(
            description,
            field_name="description",
            max_length=MAX_DESCRIPTION_LENGTH,
        )
    except PromptValidationError as exc:
        raise AIValidationError(str(exc)) from exc

    normalized_tone = validate_tone(tone)
    clean_recipient = _validate_optional_field(
        recipient_context,
        field_name="Recipient context",
        max_length=MAX_RECIPIENT_CONTEXT_LENGTH,
    )
    clean_extra = _validate_optional_field(
        additional_instructions,
        field_name="Additional instructions",
        max_length=MAX_ADDITIONAL_INSTRUCTIONS_LENGTH,
    )

    instructions = f"{BASE_EMAIL_INSTRUCTIONS}\n\nTone requirement: {TONE_GUIDANCE[normalized_tone]}"

    prompt_parts = [f"Email request: {clean_description}"]
    if clean_recipient is not None:
        prompt_parts.append(f"Recipient context: {clean_recipient}")
    if clean_extra is not None:
        prompt_parts.append(f"Additional instructions: {clean_extra}")

    user_input = "\n\n".join(prompt_parts)
    return instructions, user_input, normalized_tone


def parse_email_draft(raw_response: str) -> tuple[str, str]:
    """Extract a clean (subject, body) pair from the AI response text."""
    if not isinstance(raw_response, str):
        raise AIResponseError("The AI service returned an invalid email draft format.")

    cleaned = normalize_text(raw_response)
    if not cleaned:
        raise AIResponseError("The AI service returned an empty email draft.")

    lines = cleaned.splitlines()
    first_line = lines[0].strip()
    match = SUBJECT_LINE_PATTERN.match(first_line)

    if match:
        subject = match.group(1).strip().strip("*").strip()
        remaining = "\n".join(lines[1:]).strip()
        body = BODY_LABEL_PATTERN.sub("", remaining, count=1).strip()

        if not subject or not body:
            raise AIResponseError("The AI service returned an incomplete email draft.")
        return subject, body

    # Fallback when the model returns a usable body without a Subject: prefix
    return "Email Draft", cleaned


def generate_email_draft(
    description: object,
    tone: object = DEFAULT_TONE,
    recipient_context: object = None,
    additional_instructions: object = None,
) -> EmailDraftResult:
    """Generate a structured email draft using Module 3's AI processing engine."""
    instructions, user_input, normalized_tone = prepare_email_prompts(
        description=description,
        tone=tone,
        recipient_context=recipient_context,
        additional_instructions=additional_instructions,
    )

    raw_response = process_ai_request(
        instructions=instructions,
        user_input=user_input,
    )

    subject, body = parse_email_draft(raw_response)
    return EmailDraftResult(
        subject=subject,
        body=body,
        tone=normalized_tone,
    )
