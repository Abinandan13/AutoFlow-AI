"""Unit tests for the Email Draft Generator module."""

import pytest

from backend.modules import email_generator
from backend.modules.ai_engine import (
    AIConfigurationError,
    AIProviderError,
    AIResponseError,
    AITimeoutError,
    AIValidationError,
)
from backend.modules.email_generator import (
    MAX_ADDITIONAL_INSTRUCTIONS_LENGTH,
    MAX_DESCRIPTION_LENGTH,
    MAX_RECIPIENT_CONTEXT_LENGTH,
    generate_email_draft,
    parse_email_draft,
    prepare_email_prompts,
    validate_tone,
)


# --- Tone & Input Validation Tests ---


@pytest.mark.parametrize(
    ("raw_tone", "expected"),
    [
        ("Professional", "Professional"),
        ("professional", "Professional"),
        ("FORMAL", "Formal"),
        ("  friendly  ", "Friendly"),
        ("concise", "Concise"),
        (None, "Professional"),
        ("   ", "Professional"),
    ],
)
def test_validate_tone_accepts_supported_values(raw_tone: object, expected: str) -> None:
    assert validate_tone(raw_tone) == expected


@pytest.mark.parametrize("bad_tone", ["sarcastic", "aggressive", "casual", 123])
def test_validate_tone_rejects_unsupported_values(bad_tone: object) -> None:
    with pytest.raises(AIValidationError):
        validate_tone(bad_tone)


def test_prepare_email_prompts_rejects_empty_description() -> None:
    with pytest.raises(AIValidationError, match="empty"):
        prepare_email_prompts("   ")


def test_prepare_email_prompts_enforces_length_limits() -> None:
    with pytest.raises(AIValidationError, match="maximum allowed length"):
        prepare_email_prompts("a" * (MAX_DESCRIPTION_LENGTH + 1))

    with pytest.raises(AIValidationError, match="Recipient context"):
        prepare_email_prompts("Valid description", recipient_context="r" * (MAX_RECIPIENT_CONTEXT_LENGTH + 1))

    with pytest.raises(AIValidationError, match="Additional instructions"):
        prepare_email_prompts(
            "Valid description",
            additional_instructions="x" * (MAX_ADDITIONAL_INSTRUCTIONS_LENGTH + 1),
        )


def test_prepare_email_prompts_includes_optional_context_and_placeholder_rules() -> None:
    instructions, user_input, tone = prepare_email_prompts(
        description="Follow up on a job interview.",
        tone="formal",
        recipient_context="Hiring manager at Acme Corp",
        additional_instructions="Keep it under 150 words.",
    )

    assert tone == "Formal"
    assert "placeholder" in instructions.lower()
    assert "do not invent" in instructions.lower()
    assert "Follow up on a job interview." in user_input
    assert "Hiring manager at Acme Corp" in user_input
    assert "Keep it under 150 words." in user_input


def test_prepare_email_prompts_omits_blank_optional_fields() -> None:
    _, user_input, tone = prepare_email_prompts(
        description="Request project status update.",
        recipient_context="   ",
        additional_instructions=None,
    )

    assert tone == "Professional"
    assert "Recipient context:" not in user_input
    assert "Additional instructions:" not in user_input


# --- Response Parsing Tests ---


def test_parse_email_draft_extracts_subject_and_body() -> None:
    raw = "Subject: Follow-Up on Interview\n\nDear [Recipient Name],\n\nThank you for your time."
    subject, body = parse_email_draft(raw)
    assert subject == "Follow-Up on Interview"
    assert body == "Dear [Recipient Name],\n\nThank you for your time."


def test_parse_email_draft_handles_markdown_labels() -> None:
    raw = "**Subject:** Project Update\n\n**Body:** Here is the latest update."
    subject, body = parse_email_draft(raw)
    assert subject == "Project Update"
    assert body == "Here is the latest update."


def test_parse_email_draft_fallback_without_subject_prefix() -> None:
    raw = "Hello [Recipient Name],\n\nPlease share the document when ready."
    subject, body = parse_email_draft(raw)
    assert subject == "Email Draft"
    assert body == raw


@pytest.mark.parametrize("bad_output", ["", "   ", "Subject: Missing Body\n\n   ", "Subject:   \n\nBody only"])
def test_parse_email_draft_rejects_empty_or_incomplete(bad_output: str) -> None:
    with pytest.raises(AIResponseError):
        parse_email_draft(bad_output)


# --- AI Engine Integration (Mocked) Tests ---


@pytest.mark.parametrize("tone", ["Professional", "Formal", "Friendly", "Concise"])
def test_generate_email_draft_all_tones_reuses_ai_engine(monkeypatch: pytest.MonkeyPatch, tone: str) -> None:
    captured: dict[str, str] = {}

    def fake_process_ai_request(instructions: str, user_input: str) -> str:
        captured["instructions"] = instructions
        captured["user_input"] = user_input
        return "Subject: Meeting Follow-Up\n\nDear [Recipient Name],\n\nThank you for meeting on [Date]."

    monkeypatch.setattr(email_generator, "process_ai_request", fake_process_ai_request)

    draft = generate_email_draft(description="Follow up after a client meeting", tone=tone)

    assert draft.subject == "Meeting Follow-Up"
    assert "[Recipient Name]" in draft.body
    assert draft.tone == tone
    assert "Tone requirement:" in captured["instructions"]
    assert "Follow up after a client meeting" in captured["user_input"]


def test_generate_email_draft_propagates_missing_api_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AI_PROVIDER", "openai")
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)

    with pytest.raises(AIConfigurationError, match="OPENAI_API_KEY"):
        generate_email_draft("Write a follow-up email")


def test_generate_email_draft_uses_ollama_without_openai_key(monkeypatch: pytest.MonkeyPatch) -> None:
    import httpx
    from backend.modules import ai_engine

    monkeypatch.setenv("AI_PROVIDER", "ollama")
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.setattr(
        ai_engine.httpx,
        "post",
        lambda url, json, timeout: httpx.Response(
            status_code=200,
            json={
                "message": {
                    "role": "assistant",
                    "content": "Subject: Follow-Up\n\nDear [Recipient Name],\n\nChecking in via Ollama.",
                }
            },
            request=httpx.Request("POST", url),
        ),
    )

    draft = generate_email_draft("Send a brief follow-up email", tone="Concise")
    assert draft.subject == "Follow-Up"
    assert "Checking in via Ollama." in draft.body
    assert draft.tone == "Concise"


def test_generate_email_draft_propagates_timeout_and_provider_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    def raise_timeout(instructions: str, user_input: str) -> str:
        raise AITimeoutError()

    monkeypatch.setattr(email_generator, "process_ai_request", raise_timeout)
    with pytest.raises(AITimeoutError):
        generate_email_draft("Write a reminder email")

    def raise_rate_limit(instructions: str, user_input: str) -> str:
        raise AIProviderError("AI service rate limit exceeded. Please try again later.", status_code=429)

    monkeypatch.setattr(email_generator, "process_ai_request", raise_rate_limit)
    with pytest.raises(AIProviderError) as exc_info:
        generate_email_draft("Write a reminder email")
    assert exc_info.value.status_code == 429
