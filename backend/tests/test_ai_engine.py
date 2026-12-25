"""Unit tests for the prompt processor and AI processing engine."""

from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from backend.modules import ai_engine
from backend.modules.ai_engine import (
    AIConfigurationError,
    AIConnectionError,
    AIProviderError,
    AIResponseError,
    AITimeoutError,
    AIValidationError,
    DEFAULT_AI_MODEL,
    generate_content,
    process_ai_request,
    summarize_text,
)
from backend.modules.prompt_processor import (
    CONTENT_GENERATION_INSTRUCTIONS,
    MAX_GENERATE_INPUT_LENGTH,
    MAX_INSTRUCTIONS_LENGTH,
    MAX_SUMMARIZE_INPUT_LENGTH,
    SUMMARIZATION_INSTRUCTIONS,
    PromptValidationError,
    normalize_text,
    prepare_custom_prompt,
    prepare_generation_prompt,
    prepare_summarization_prompt,
    validate_text,
)


def _make_mock_client(output_text: str | None = "Mock AI response", side_effect: Exception | None = None) -> MagicMock:
    """Build a mock OpenAI client exposing responses.create."""
    mock_client = MagicMock()
    if side_effect is not None:
        mock_client.responses.create.side_effect = side_effect
    else:
        mock_client.responses.create.return_value = SimpleNamespace(output_text=output_text)
    return mock_client


# --- Prompt Processor Tests ---


def test_normalize_text_trims_and_collapses_blank_lines() -> None:
    raw = "  Line 1\r\n\r\n\r\n\r\nLine 2\rLine 3   "
    assert normalize_text(raw) == "Line 1\n\nLine 2\nLine 3"


def test_validate_text_rejects_empty_and_whitespace() -> None:
    with pytest.raises(PromptValidationError, match="cannot be empty"):
        validate_text("")
    with pytest.raises(PromptValidationError, match="cannot be empty"):
        validate_text("   \n\t  ")


def test_validate_text_rejects_non_string() -> None:
    with pytest.raises(PromptValidationError, match="valid string"):
        validate_text(None)  # type: ignore[arg-type]


def test_validate_text_enforces_max_length() -> None:
    with pytest.raises(PromptValidationError, match="maximum allowed length"):
        validate_text("a" * (MAX_GENERATE_INPUT_LENGTH + 1), field_name="prompt", max_length=MAX_GENERATE_INPUT_LENGTH)


def test_prepare_summarization_prompt() -> None:
    instructions, cleaned = prepare_summarization_prompt("  Quarterly report details.  ")
    assert instructions == SUMMARIZATION_INSTRUCTIONS
    assert cleaned == "Quarterly report details."


def test_prepare_generation_prompt() -> None:
    instructions, cleaned = prepare_generation_prompt("  Write a welcome email.  ")
    assert instructions == CONTENT_GENERATION_INSTRUCTIONS
    assert cleaned == "Write a welcome email."


def test_prepare_custom_prompt_enforces_instruction_length() -> None:
    with pytest.raises(PromptValidationError, match="Instructions"):
        prepare_custom_prompt("x" * (MAX_INSTRUCTIONS_LENGTH + 1), "Valid input")


def test_prepare_summarization_prompt_enforces_length_limit() -> None:
    with pytest.raises(PromptValidationError, match="maximum allowed length"):
        prepare_summarization_prompt("a" * (MAX_SUMMARIZE_INPUT_LENGTH + 1))


# --- AI Engine Validation & Configuration Tests ---


def test_summarize_text_rejects_empty_input() -> None:
    with pytest.raises(AIValidationError):
        summarize_text("   ")


def test_generate_content_rejects_empty_input() -> None:
    with pytest.raises(AIValidationError):
        generate_content("")


def test_process_ai_request_rejects_invalid_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "test-key-not-real")
    with pytest.raises(AIValidationError, match="Timeout"):
        process_ai_request("Follow instructions", "Sample text", timeout=0)


def test_process_ai_request_missing_api_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AI_PROVIDER", "openai")
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    with pytest.raises(AIConfigurationError, match="OPENAI_API_KEY"):
        process_ai_request("Follow instructions", "Sample text")


# --- AI Engine Mocked Response Tests (OpenAI Optional Provider) ---


def test_process_ai_request_success_uses_env_model(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AI_PROVIDER", "openai")
    monkeypatch.setenv("OPENAI_API_KEY", "test-key-not-real")
    monkeypatch.setenv("AI_MODEL", "gpt-4.1-mini")
    mock_client = _make_mock_client(output_text="  Clean response text.  ")
    monkeypatch.setattr(ai_engine, "_create_openai_client", lambda api_key, timeout: mock_client)

    result = process_ai_request("Be concise.", "Explain FastAPI.", timeout=15.0)

    assert result == "Clean response text."
    mock_client.responses.create.assert_called_once_with(
        model="gpt-4.1-mini",
        instructions="Be concise.",
        input="Explain FastAPI.",
        timeout=15.0,
    )


def test_process_ai_request_uses_default_model_when_unset(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AI_PROVIDER", "openai")
    monkeypatch.setenv("OPENAI_API_KEY", "test-key-not-real")
    monkeypatch.delenv("AI_MODEL", raising=False)
    mock_client = _make_mock_client(output_text="Default model response")
    monkeypatch.setattr(ai_engine, "_create_openai_client", lambda api_key, timeout: mock_client)

    result = process_ai_request("Be concise.", "Hello")

    assert result == "Default model response"
    call_kwargs = mock_client.responses.create.call_args.kwargs
    assert call_kwargs["model"] == DEFAULT_AI_MODEL


def test_summarize_text_success(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AI_PROVIDER", "openai")
    monkeypatch.setenv("OPENAI_API_KEY", "test-key-not-real")
    mock_client = _make_mock_client(output_text="Short summary.")
    monkeypatch.setattr(ai_engine, "_create_openai_client", lambda api_key, timeout: mock_client)

    result = summarize_text("  A long paragraph about task automation workflows.  ")

    assert result == "Short summary."
    call_kwargs = mock_client.responses.create.call_args.kwargs
    assert call_kwargs["instructions"] == SUMMARIZATION_INSTRUCTIONS
    assert call_kwargs["input"] == "A long paragraph about task automation workflows."


def test_generate_content_success(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AI_PROVIDER", "openai")
    monkeypatch.setenv("OPENAI_API_KEY", "test-key-not-real")
    mock_client = _make_mock_client(output_text="Subject: Project Update\n\nHello team,")
    monkeypatch.setattr(ai_engine, "_create_openai_client", lambda api_key, timeout: mock_client)

    result = generate_content("Write a professional project update email.")

    assert result == "Subject: Project Update\n\nHello team,"
    call_kwargs = mock_client.responses.create.call_args.kwargs
    assert call_kwargs["instructions"] == CONTENT_GENERATION_INSTRUCTIONS
    assert call_kwargs["input"] == "Write a professional project update email."


# --- AI Engine Error Handling Tests ---


def test_process_ai_request_handles_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AI_PROVIDER", "openai")
    monkeypatch.setenv("OPENAI_API_KEY", "test-key-not-real")
    mock_client = _make_mock_client(side_effect=TimeoutError("request timed out"))
    monkeypatch.setattr(ai_engine, "_create_openai_client", lambda api_key, timeout: mock_client)

    with pytest.raises(AITimeoutError, match="timed out"):
        process_ai_request("Summarize.", "Some text")


def test_process_ai_request_handles_connection_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AI_PROVIDER", "openai")
    monkeypatch.setenv("OPENAI_API_KEY", "test-key-not-real")
    mock_client = _make_mock_client(side_effect=ConnectionError("network unreachable"))
    monkeypatch.setattr(ai_engine, "_create_openai_client", lambda api_key, timeout: mock_client)

    with pytest.raises(AIConnectionError, match="Unable to connect"):
        process_ai_request("Summarize.", "Some text")


def test_process_ai_request_hides_sensitive_provider_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_secret = "sk-secret-do-not-expose-12345"
    monkeypatch.setenv("AI_PROVIDER", "openai")
    monkeypatch.setenv("OPENAI_API_KEY", fake_secret)
    mock_client = _make_mock_client(side_effect=RuntimeError(f"Provider rejected key {fake_secret}"))
    monkeypatch.setattr(ai_engine, "_create_openai_client", lambda api_key, timeout: mock_client)

    with pytest.raises(AIProviderError) as exc_info:
        process_ai_request("Summarize.", "Some text")

    assert fake_secret not in exc_info.value.message


@pytest.mark.parametrize("bad_response", [None, SimpleNamespace(), SimpleNamespace(output_text="   "), SimpleNamespace(output_text=123)])
def test_process_ai_request_handles_invalid_response(monkeypatch: pytest.MonkeyPatch, bad_response: object) -> None:
    monkeypatch.setenv("AI_PROVIDER", "openai")
    monkeypatch.setenv("OPENAI_API_KEY", "test-key-not-real")
    mock_client = MagicMock()
    mock_client.responses.create.return_value = bad_response
    monkeypatch.setattr(ai_engine, "_create_openai_client", lambda api_key, timeout: mock_client)

    with pytest.raises(AIResponseError):
        process_ai_request("Summarize.", "Some text")


# --- OpenAI HTTP 429 / RateLimitError Classification & Safe Logging Tests ---


def _make_rate_limit_error(
    *,
    code: str | None = None,
    err_type: str | None = None,
    message: str = "Provider raw message",
    request_id: str | None = "req_test_123",
    retry_after: str | None = None,
    use_body_only: bool = False,
) -> Exception:
    """Build a real openai.RateLimitError without making network requests."""
    import httpx2
    import openai

    headers = {"authorization": "Bearer sk-super-secret-header-value"}
    if request_id:
        headers["x-request-id"] = request_id
    if retry_after:
        headers["retry-after"] = retry_after

    response = httpx2.Response(
        status_code=429,
        headers=headers,
        request=httpx2.Request("POST", "https://api.openai.com/v1/responses"),
    )
    body = {"error": {"code": code, "type": err_type, "message": message}}
    err = openai.RateLimitError(message=message, response=response, body=body)
    if use_body_only:
        err.code = None
        err.type = None
    return err


def test_create_openai_client_disables_blind_retries() -> None:
    assert ai_engine.MAX_RETRIES == 0


def test_rate_limit_error_insufficient_quota(monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
    fake_secret = "sk-secret-do-not-log-999"
    user_prompt = "PRIVATE USER PROMPT TEXT 777"
    monkeypatch.setenv("AI_PROVIDER", "openai")
    monkeypatch.setenv("OPENAI_API_KEY", fake_secret)

    exc = _make_rate_limit_error(
        code="insufficient_quota",
        err_type="insufficient_quota",
        message=f"Quota exceeded for key {fake_secret}",
        request_id="req_quota_001",
    )
    mock_client = _make_mock_client(side_effect=exc)
    monkeypatch.setattr(ai_engine, "_create_openai_client", lambda api_key, timeout: mock_client)

    with caplog.at_level("ERROR", logger="backend.modules.ai_engine"):
        with pytest.raises(AIProviderError) as exc_info:
            process_ai_request("Summarize.", user_prompt)

    assert exc_info.value.status_code == 429
    assert exc_info.value.error_code == "insufficient_quota"
    assert "quota" in exc_info.value.message.lower()
    assert "billing" in exc_info.value.message.lower()
    assert fake_secret not in exc_info.value.message
    assert user_prompt not in exc_info.value.message

    # Safe diagnostic metadata is logged; secrets and prompts are never logged
    log_output = caplog.text
    assert "error_code=insufficient_quota" in log_output
    assert "status_code=429" in log_output
    assert "request_id=req_quota_001" in log_output
    assert fake_secret not in log_output
    assert "Bearer" not in log_output
    assert user_prompt not in log_output
    assert "sk-super-secret-header-value" not in log_output


def test_rate_limit_error_rate_limit_exceeded(monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
    monkeypatch.setenv("AI_PROVIDER", "openai")
    monkeypatch.setenv("OPENAI_API_KEY", "test-key-not-real")
    exc = _make_rate_limit_error(
        code="rate_limit_exceeded",
        err_type="tokens",
        retry_after="20",
        request_id="req_rl_002",
        use_body_only=True,
    )
    mock_client = _make_mock_client(side_effect=exc)
    monkeypatch.setattr(ai_engine, "_create_openai_client", lambda api_key, timeout: mock_client)

    with caplog.at_level("ERROR", logger="backend.modules.ai_engine"):
        with pytest.raises(AIProviderError) as exc_info:
            process_ai_request("Generate.", "Hello world")

    assert exc_info.value.status_code == 429
    assert exc_info.value.error_code == "rate_limit_exceeded"
    assert "rate limit exceeded" in exc_info.value.message.lower()
    assert "wait a moment" in exc_info.value.message.lower()

    assert "error_code=rate_limit_exceeded" in caplog.text
    assert "error_type=tokens" in caplog.text
    assert "retry_after=20" in caplog.text
    assert "request_id=req_rl_002" in caplog.text


def test_rate_limit_error_other_429(monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
    monkeypatch.setenv("AI_PROVIDER", "openai")
    monkeypatch.setenv("OPENAI_API_KEY", "test-key-not-real")
    exc = _make_rate_limit_error(
        code="usage_cap_reached",
        err_type="usage_limit",
        message="Sensitive internal quota detail",
        request_id="req_other_003",
    )
    mock_client = _make_mock_client(side_effect=exc)
    monkeypatch.setattr(ai_engine, "_create_openai_client", lambda api_key, timeout: mock_client)

    with caplog.at_level("ERROR", logger="backend.modules.ai_engine"):
        with pytest.raises(AIProviderError) as exc_info:
            process_ai_request("Summarize.", "Sample text")

    assert exc_info.value.status_code == 429
    assert exc_info.value.error_code == "usage_cap_reached"
    assert "usage limits" in exc_info.value.message.lower()
    assert "Sensitive internal quota detail" not in exc_info.value.message
    assert "error_code=usage_cap_reached" in caplog.text
    assert "request_id=req_other_003" in caplog.text


# --- Ollama Default Local AI Provider Tests ---


def _make_httpx_response(status_code: int, json_data: object) -> object:
    import httpx

    return httpx.Response(
        status_code=status_code,
        json=json_data,
        request=httpx.Request("POST", "http://localhost:11434/api/chat"),
    )


@pytest.mark.parametrize("provider_env", [None, "", "none", "ollama"])
def test_ollama_is_default_provider_without_openai_key(
    monkeypatch: pytest.MonkeyPatch, provider_env: str | None
) -> None:
    if provider_env is None:
        monkeypatch.delenv("AI_PROVIDER", raising=False)
    else:
        monkeypatch.setenv("AI_PROVIDER", provider_env)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.setenv("OLLAMA_BASE_URL", "http://localhost:11434")
    monkeypatch.setenv("OLLAMA_MODEL", "qwen2.5:1.5b")

    captured: dict[str, object] = {}

    def fake_post(url: str, json: dict, timeout: float) -> object:
        captured["url"] = url
        captured["json"] = json
        captured["timeout"] = timeout
        return _make_httpx_response(
            200,
            {"message": {"role": "assistant", "content": "  Local Ollama response.  "}},
        )

    monkeypatch.setattr(ai_engine.httpx, "post", fake_post)

    result = generate_content("Write a short greeting.")

    assert result == "Local Ollama response."
    assert captured["url"] == "http://localhost:11434/api/chat"
    assert captured["json"]["model"] == "qwen2.5:1.5b"
    assert captured["json"]["stream"] is False
    assert captured["json"]["messages"][0]["role"] == "system"
    assert captured["json"]["messages"][1] == {"role": "user", "content": "Write a short greeting."}


def test_ollama_summarize_text_success(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AI_PROVIDER", "ollama")
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)

    monkeypatch.setattr(
        ai_engine.httpx,
        "post",
        lambda url, json, timeout: _make_httpx_response(
            200,
            {"message": {"role": "assistant", "content": "Concise local summary."}},
        ),
    )

    result = summarize_text("AutoFlow AI automates PDFs, Excel, files, and emails locally.")
    assert result == "Concise local summary."


def test_ollama_connection_failure_returns_safe_error(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    import httpx

    monkeypatch.setenv("AI_PROVIDER", "ollama")
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    sensitive_prompt = "CONFIDENTIAL_PROMPT_XYZ"

    def raise_connect(url: str, json: dict, timeout: float) -> object:
        raise httpx.ConnectError("Connection refused", request=httpx.Request("POST", url))

    monkeypatch.setattr(ai_engine.httpx, "post", raise_connect)

    with caplog.at_level("ERROR", logger="backend.modules.ai_engine"):
        with pytest.raises(AIConnectionError, match="Ollama"):
            generate_content(sensitive_prompt)

    assert sensitive_prompt not in caplog.text


def test_ollama_timeout_returns_504_error(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    import httpx

    monkeypatch.setenv("AI_PROVIDER", "ollama")

    def raise_timeout(url: str, json: dict, timeout: float) -> object:
        raise httpx.ReadTimeout("Timed out", request=httpx.Request("POST", url))

    monkeypatch.setattr(ai_engine.httpx, "post", raise_timeout)

    with caplog.at_level("ERROR", logger="backend.modules.ai_engine"):
        with pytest.raises(AITimeoutError, match="timed out"):
            summarize_text("Some text to summarize.")

    assert "timed out" in caplog.text.lower()


def test_ollama_model_not_downloaded_returns_configuration_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AI_PROVIDER", "ollama")
    monkeypatch.setenv("OLLAMA_MODEL", "qwen2.5:1.5b")

    monkeypatch.setattr(
        ai_engine.httpx,
        "post",
        lambda url, json, timeout: _make_httpx_response(
            404,
            {"error": "model 'qwen2.5:1.5b' not found, try pulling it first"},
        ),
    )

    with pytest.raises(AIConfigurationError, match="ollama pull qwen2.5:1.5b"):
        generate_content("Hello")


@pytest.mark.parametrize(
    "bad_payload",
    [
        {},
        {"message": {}},
        {"message": {"content": "   "}},
        {"message": {"content": 123}},
    ],
)
def test_ollama_empty_or_invalid_response_raises_error(
    monkeypatch: pytest.MonkeyPatch, bad_payload: dict
) -> None:
    monkeypatch.setenv("AI_PROVIDER", "ollama")
    monkeypatch.setattr(
        ai_engine.httpx,
        "post",
        lambda url, json, timeout: _make_httpx_response(200, bad_payload),
    )

    with pytest.raises(AIResponseError):
        generate_content("Hello")
