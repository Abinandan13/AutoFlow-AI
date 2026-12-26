"""AI processing engine supporting local Ollama (default) and optional OpenAI."""

import logging
import os
import re
from typing import Any

import httpx

# Ensure .env is loaded through the existing configuration module
import backend.config  # noqa: F401
from backend.modules.prompt_processor import (
    PromptValidationError,
    prepare_custom_prompt,
    prepare_generation_prompt,
    prepare_summarization_prompt,
)

logger = logging.getLogger(__name__)

DEFAULT_AI_PROVIDER = "ollama"
SUPPORTED_AI_PROVIDERS = {"ollama", "openai"}

DEFAULT_OLLAMA_BASE_URL = "http://localhost:11434"
DEFAULT_OLLAMA_MODEL = "qwen2.5:1.5b"

DEFAULT_AI_MODEL = "gpt-4.1-mini"
DEFAULT_TIMEOUT_SECONDS = 60.0
# Do not blindly retry provider errors such as insufficient_quota (HTTP 429)
MAX_RETRIES = 0
SAFE_DIAG_PATTERN = re.compile(r"^[A-Za-z0-9_.:/\-, ]{1,100}$")


class AIEngineError(Exception):
    """Base exception for AI engine errors with a safe user-facing message."""

    def __init__(self, message: str, status_code: int = 500) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


class AIValidationError(AIEngineError):
    """Raised when AI input or parameters are invalid."""

    def __init__(self, message: str) -> None:
        super().__init__(message, status_code=400)


class AIConfigurationError(AIEngineError):
    """Raised when required AI configuration or SDK dependencies are missing."""

    def __init__(self, message: str) -> None:
        super().__init__(message, status_code=503)


class AITimeoutError(AIEngineError):
    """Raised when an AI provider request times out."""

    def __init__(self, message: str = "The AI request timed out. Please try again.") -> None:
        super().__init__(message, status_code=504)


class AIConnectionError(AIEngineError):
    """Raised when connecting to the AI provider fails."""

    def __init__(
        self,
        message: str = "Unable to connect to the AI service. Please try again later.",
    ) -> None:
        super().__init__(message, status_code=502)


class AIResponseError(AIEngineError):
    """Raised when the AI provider returns an empty or invalid response."""

    def __init__(self, message: str = "The AI service returned an invalid response.") -> None:
        super().__init__(message, status_code=502)


class AIProviderError(AIEngineError):
    """Raised when the AI provider returns an error response."""

    def __init__(
        self,
        message: str = "The AI service encountered an error while processing the request.",
        status_code: int = 502,
        error_code: str | None = None,
    ) -> None:
        super().__init__(message, status_code=status_code)
        self.error_code = error_code


def _get_ai_provider() -> str:
    """Resolve the active AI provider, defaulting to local Ollama in local environments."""
    raw_provider = os.getenv("AI_PROVIDER", "").strip().lower()
    if not raw_provider or raw_provider == "none":
        # On cloud hosts like Render, local Ollama is not running by default
        if os.getenv("RENDER", "").strip().lower() in {"1", "true", "yes"}:
            if os.getenv("OPENAI_API_KEY", "").strip():
                return "openai"
            raise AIConfigurationError(
                "AI service is not configured for this cloud deployment. "
                "Set OPENAI_API_KEY or run locally with Ollama."
            )
        return DEFAULT_AI_PROVIDER
    if raw_provider not in SUPPORTED_AI_PROVIDERS:
        raise AIConfigurationError(
            "Unsupported AI provider configured. Supported providers are 'ollama' and 'openai'."
        )
    return raw_provider


def _get_ollama_base_url() -> str:
    """Read and validate the Ollama base URL from the environment."""
    raw_url = os.getenv("OLLAMA_BASE_URL", "").strip() or DEFAULT_OLLAMA_BASE_URL
    cleaned = raw_url.rstrip("/")
    if not cleaned.startswith(("http://", "https://")):
        raise AIConfigurationError(
            "Invalid OLLAMA_BASE_URL configuration. Expected an http:// or https:// URL."
        )
    return cleaned


def _get_ollama_model_name() -> str:
    """Read the configured Ollama model name from the environment with a default fallback."""
    return os.getenv("OLLAMA_MODEL", "").strip() or DEFAULT_OLLAMA_MODEL


def _get_api_key() -> str:
    """Read the OpenAI API key from the environment without exposing it."""
    api_key = os.getenv("OPENAI_API_KEY", "").strip()
    if not api_key:
        raise AIConfigurationError(
            "AI service is not configured. Please set the OPENAI_API_KEY environment variable."
        )
    return api_key


def _get_model_name() -> str:
    """Read the configured OpenAI model name from the environment with a default fallback."""
    return os.getenv("AI_MODEL", "").strip() or DEFAULT_AI_MODEL


def _load_openai_module() -> Any:
    """Import the official OpenAI SDK or raise a configuration error if missing."""
    try:
        import openai
    except ImportError as exc:
        logger.error("OpenAI SDK is not installed.")
        raise AIConfigurationError(
            "AI service dependency is missing. Install the 'openai' package."
        ) from exc
    return openai


def _create_openai_client(api_key: str, timeout: float = DEFAULT_TIMEOUT_SECONDS) -> Any:
    """Create and return an OpenAI SDK client instance."""
    openai = _load_openai_module()
    return openai.OpenAI(
        api_key=api_key,
        timeout=timeout,
        max_retries=MAX_RETRIES,
    )


def _extract_output_text(response: Any) -> str:
    """Extract and validate clean output text from an OpenAI Responses API response."""
    if response is None:
        raise AIResponseError("The AI service returned an empty response.")

    output_text = getattr(response, "output_text", None)
    if not isinstance(output_text, str):
        raise AIResponseError("The AI service returned an invalid response format.")

    cleaned = output_text.strip()
    if not cleaned:
        raise AIResponseError("The AI service returned an empty text response.")

    return cleaned


def _extract_ollama_output_text(payload: Any) -> str:
    """Extract and validate clean assistant text from an Ollama /api/chat JSON response."""
    if not isinstance(payload, dict):
        raise AIResponseError("The local AI service returned an invalid response format.")

    content: Any = None
    message = payload.get("message")
    if isinstance(message, dict):
        content = message.get("content")
    elif "response" in payload:
        content = payload.get("response")

    if not isinstance(content, str):
        raise AIResponseError("The local AI service returned an invalid response format.")

    cleaned = content.strip()
    if not cleaned:
        raise AIResponseError("The local AI service returned an empty response.")

    return cleaned


def _post_ollama_chat(
    *,
    base_url: str,
    model: str,
    instructions: str,
    user_input: str,
    timeout: float,
) -> httpx.Response:
    """Send a non-streaming chat completion request to the local Ollama API."""
    endpoint = f"{base_url}/api/chat"
    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": instructions},
            {"role": "user", "content": user_input},
        ],
        "stream": False,
    }
    return httpx.post(endpoint, json=payload, timeout=timeout)


def _handle_ollama_error_response(response: httpx.Response, model: str) -> AIEngineError:
    """Translate non-2xx Ollama HTTP responses into safe, user-friendly errors."""
    error_text = ""
    try:
        body = response.json()
        if isinstance(body, dict) and isinstance(body.get("error"), str):
            error_text = body["error"].lower()
    except ValueError:
        error_text = ""

    logger.error(
        "Ollama request failed (status_code=%s, model=%s).",
        response.status_code,
        model,
    )

    if response.status_code == 404 or "not found" in error_text or "pull" in error_text:
        return AIConfigurationError(
            f"Local AI model '{model}' is not available in Ollama. Please download it with 'ollama pull {model}'."
        )

    return AIProviderError(
        "The local Ollama AI service returned an error while processing the request.",
        status_code=502,
    )


def _process_ollama_request(
    instructions: str,
    user_input: str,
    timeout: float,
) -> str:
    """Execute an AI request against the local Ollama /api/chat endpoint."""
    base_url = _get_ollama_base_url()
    model = _get_ollama_model_name()

    try:
        response = _post_ollama_chat(
            base_url=base_url,
            model=model,
            instructions=instructions,
            user_input=user_input,
            timeout=timeout,
        )
    except httpx.TimeoutException:
        logger.error("Ollama request timed out (model=%s, timeout=%s).", model, timeout)
        raise AITimeoutError("The local AI request timed out. Please try again.") from None
    except (httpx.ConnectError, httpx.NetworkError) as exc:
        logger.error("Unable to connect to Ollama (%s, model=%s).", type(exc).__name__, model)
        raise AIConnectionError(
            "Unable to connect to the local Ollama AI service. Please ensure Ollama is running."
        ) from None
    except httpx.HTTPError as exc:
        logger.error("Ollama HTTP client error (%s, model=%s).", type(exc).__name__, model)
        raise AIConnectionError(
            "Unable to communicate with the local Ollama AI service."
        ) from None

    if response.status_code >= 400:
        raise _handle_ollama_error_response(response, model=model)

    try:
        data = response.json()
    except ValueError:
        logger.error("Ollama returned non-JSON response (status_code=%s).", response.status_code)
        raise AIResponseError("The local AI service returned an invalid response.") from None

    return _extract_ollama_output_text(data)


def _safe_diag_value(value: Any) -> str | None:
    """Return a sanitized diagnostic token safe for server logs, or None."""
    if not isinstance(value, str):
        return None
    cleaned = value.strip()
    if not cleaned or not SAFE_DIAG_PATTERN.fullmatch(cleaned):
        return None
    return cleaned


def _extract_provider_error_details(exc: Exception) -> dict[str, Any]:
    """Extract only safe, non-sensitive diagnostic fields from a provider exception.

    Never reads Authorization headers, API keys, user prompts, or raw error messages.
    """
    raw_status = getattr(exc, "status_code", None)
    status_code = raw_status if isinstance(raw_status, int) and not isinstance(raw_status, bool) else None

    raw_code = getattr(exc, "code", None)
    raw_type = getattr(exc, "type", None)

    body = getattr(exc, "body", None)
    if isinstance(body, dict):
        error_obj = body.get("error")
        if isinstance(error_obj, dict):
            if raw_code is None:
                raw_code = error_obj.get("code")
            if raw_type is None:
                raw_type = error_obj.get("type")

    request_id = _safe_diag_value(getattr(exc, "request_id", None))
    retry_after: str | None = None

    response = getattr(exc, "response", None)
    headers = getattr(response, "headers", None)
    if headers is not None and hasattr(headers, "get"):
        if request_id is None:
            request_id = _safe_diag_value(headers.get("x-request-id"))
        retry_after = _safe_diag_value(headers.get("retry-after"))

    return {
        "status_code": status_code,
        "error_code": _safe_diag_value(raw_code),
        "error_type": _safe_diag_value(raw_type),
        "request_id": request_id,
        "retry_after": retry_after,
    }


def _classify_rate_limit_error(details: dict[str, Any]) -> AIProviderError:
    """Return a clear user-friendly HTTP 429 error based on safe provider error codes."""
    code = (details.get("error_code") or "").lower()
    err_type = (details.get("error_type") or "").lower()

    if code == "insufficient_quota" or err_type == "insufficient_quota":
        return AIProviderError(
            "AI service quota exceeded. Please check your OpenAI billing and available credits.",
            status_code=429,
            error_code="insufficient_quota",
        )

    if code == "rate_limit_exceeded" or err_type in {"tokens", "requests", "rate_limit_error"}:
        return AIProviderError(
            "AI service rate limit exceeded. Please wait a moment and try again.",
            status_code=429,
            error_code=details.get("error_code") or "rate_limit_exceeded",
        )

    return AIProviderError(
        "The AI service temporarily rejected the request due to rate or usage limits. Please try again later.",
        status_code=429,
        error_code=details.get("error_code"),
    )


def _map_provider_exception(exc: Exception, details: dict[str, Any] | None = None) -> AIEngineError:
    """Translate provider and network exceptions into safe AIEngineError instances."""
    if isinstance(exc, TimeoutError):
        return AITimeoutError()
    if isinstance(exc, ConnectionError):
        return AIConnectionError()

    error_details = details if details is not None else _extract_provider_error_details(exc)

    try:
        import openai
    except ImportError:
        if error_details.get("status_code") == 429:
            return _classify_rate_limit_error(error_details)
        return AIProviderError()

    # Check most specific OpenAI SDK subclasses first (timeout inherits from connection)
    if isinstance(exc, openai.APITimeoutError):
        return AITimeoutError()
    if isinstance(exc, openai.APIConnectionError):
        return AIConnectionError()
    if isinstance(exc, openai.AuthenticationError):
        return AIProviderError(
            "AI service authentication failed. Verify server API configuration.",
            status_code=502,
            error_code=error_details.get("error_code"),
        )
    if isinstance(exc, openai.RateLimitError) or error_details.get("status_code") == 429:
        return _classify_rate_limit_error(error_details)
    if isinstance(exc, openai.APIError):
        return AIProviderError(
            "The AI provider returned an error while processing the request.",
            status_code=502,
            error_code=error_details.get("error_code"),
        )

    return AIProviderError()


def _process_openai_request(
    instructions: str,
    user_input: str,
    timeout: float,
) -> str:
    """Execute an AI request against the optional OpenAI Responses API."""
    api_key = _get_api_key()
    model = _get_model_name()
    client = _create_openai_client(api_key=api_key, timeout=timeout)

    try:
        response = client.responses.create(
            model=model,
            instructions=instructions,
            input=user_input,
            timeout=timeout,
        )
    except AIEngineError:
        raise
    except Exception as exc:
        details = _extract_provider_error_details(exc)
        logger.error(
            "AI provider request failed (exception=%s, status_code=%s, error_code=%s, error_type=%s, request_id=%s, retry_after=%s).",
            type(exc).__name__,
            details["status_code"],
            details["error_code"],
            details["error_type"],
            details["request_id"],
            details["retry_after"],
        )
        raise _map_provider_exception(exc, details=details) from None

    return _extract_output_text(response)


def process_ai_request(
    instructions: str,
    user_input: str,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
) -> str:
    """Send a validated request to the configured AI provider and return clean text.

    Defaults to local Ollama (`http://localhost:11434/api/chat`). Set `AI_PROVIDER=openai`
    to use the optional OpenAI Responses API instead.
    """
    try:
        clean_instructions, clean_input = prepare_custom_prompt(instructions, user_input)
    except PromptValidationError as exc:
        raise AIValidationError(str(exc)) from exc

    if not isinstance(timeout, (int, float)) or timeout <= 0:
        raise AIValidationError("Timeout must be a positive number.")

    provider = _get_ai_provider()
    if provider == "ollama":
        return _process_ollama_request(
            instructions=clean_instructions,
            user_input=clean_input,
            timeout=float(timeout),
        )

    return _process_openai_request(
        instructions=clean_instructions,
        user_input=clean_input,
        timeout=float(timeout),
    )


def summarize_text(text: str) -> str:
    """Summarize the provided text using the configured AI provider."""
    try:
        instructions, clean_text = prepare_summarization_prompt(text)
    except PromptValidationError as exc:
        raise AIValidationError(str(exc)) from exc

    return process_ai_request(instructions=instructions, user_input=clean_text)


def generate_content(prompt: str) -> str:
    """Generate content from the provided prompt using the configured AI provider."""
    try:
        instructions, clean_prompt = prepare_generation_prompt(prompt)
    except PromptValidationError as exc:
        raise AIValidationError(str(exc)) from exc

    return process_ai_request(instructions=instructions, user_input=clean_prompt)
