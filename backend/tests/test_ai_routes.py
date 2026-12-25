"""API route tests for the AutoFlow AI endpoints."""

import pytest
from fastapi.testclient import TestClient

from backend.main import app
from backend.modules.ai_engine import (
    AIConfigurationError,
    AIConnectionError,
    AIProviderError,
    AITimeoutError,
)
from backend.routes import ai_routes

client = TestClient(app)


# --- Existing Foundation Endpoint Regression Tests ---


def test_root_endpoint_still_works() -> None:
    response = client.get("/")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "success"
    assert data["project"] == "AutoFlow AI"


def test_health_endpoint_still_works() -> None:
    response = client.get("/api/health")
    assert response.status_code == 200
    assert response.json() == {
        "status": "success",
        "message": "AutoFlow AI backend is running",
    }


# --- Summarization Endpoint Tests ---


def test_summarize_endpoint_success(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ai_routes, "summarize_text", lambda text: "Concise summary result.")

    response = client.post("/api/ai/summarize", json={"text": "Long text to summarize."})

    assert response.status_code == 200
    assert response.json() == {
        "status": "success",
        "result": "Concise summary result.",
        "message": "Text summarized successfully",
    }


def test_summarize_endpoint_empty_input() -> None:
    response = client.post("/api/ai/summarize", json={"text": "   "})

    assert response.status_code == 400
    data = response.json()
    assert data["status"] == "error"
    assert "empty" in data["message"].lower()


def test_summarize_endpoint_invalid_payload() -> None:
    response = client.post("/api/ai/summarize", json={})

    assert response.status_code == 422
    assert response.json()["status"] == "error"


def test_summarize_endpoint_missing_api_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AI_PROVIDER", "openai")
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)

    response = client.post("/api/ai/summarize", json={"text": "Valid text to summarize."})

    assert response.status_code == 503
    data = response.json()
    assert data["status"] == "error"
    assert "OPENAI_API_KEY" in data["message"]


def test_summarize_endpoint_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    def raise_timeout(_: str) -> str:
        raise AITimeoutError()

    monkeypatch.setattr(ai_routes, "summarize_text", raise_timeout)

    response = client.post("/api/ai/summarize", json={"text": "Valid text."})

    assert response.status_code == 504
    assert response.json()["status"] == "error"


def test_summarize_endpoint_provider_error(monkeypatch: pytest.MonkeyPatch) -> None:
    def raise_provider_error(_: str) -> str:
        raise AIProviderError("The AI service encountered an error while processing the request.")

    monkeypatch.setattr(ai_routes, "summarize_text", raise_provider_error)

    response = client.post("/api/ai/summarize", json={"text": "Valid text."})

    assert response.status_code == 502
    assert response.json()["status"] == "error"


# --- Content Generation Endpoint Tests ---


def test_generate_endpoint_success(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ai_routes, "generate_content", lambda prompt: "Generated professional email.")

    response = client.post("/api/ai/generate", json={"prompt": "Write a professional email"})

    assert response.status_code == 200
    assert response.json() == {
        "status": "success",
        "result": "Generated professional email.",
        "message": "Content generated successfully",
    }


def test_generate_endpoint_empty_input() -> None:
    response = client.post("/api/ai/generate", json={"prompt": ""})

    assert response.status_code == 400
    data = response.json()
    assert data["status"] == "error"
    assert "empty" in data["message"].lower()


def test_generate_endpoint_invalid_payload() -> None:
    response = client.post("/api/ai/generate", json={})

    assert response.status_code == 422
    assert response.json()["status"] == "error"


def test_generate_endpoint_connection_error(monkeypatch: pytest.MonkeyPatch) -> None:
    def raise_connection_error(_: str) -> str:
        raise AIConnectionError()

    monkeypatch.setattr(ai_routes, "generate_content", raise_connection_error)

    response = client.post("/api/ai/generate", json={"prompt": "Write a memo"})

    assert response.status_code == 502
    assert response.json()["status"] == "error"


def test_generate_endpoint_missing_configuration(monkeypatch: pytest.MonkeyPatch) -> None:
    def raise_config_error(_: str) -> str:
        raise AIConfigurationError("AI service is not configured.")

    monkeypatch.setattr(ai_routes, "generate_content", raise_config_error)

    response = client.post("/api/ai/generate", json={"prompt": "Write a memo"})

    assert response.status_code == 503
    assert response.json()["status"] == "error"


def test_summarize_endpoint_insufficient_quota_429(monkeypatch: pytest.MonkeyPatch) -> None:
    def raise_quota(_: str) -> str:
        raise AIProviderError(
            "AI service quota exceeded. Please check your OpenAI billing and available credits.",
            status_code=429,
            error_code="insufficient_quota",
        )

    monkeypatch.setattr(ai_routes, "summarize_text", raise_quota)

    response = client.post("/api/ai/summarize", json={"text": "Sample text."})

    assert response.status_code == 429
    data = response.json()
    assert data["status"] == "error"
    assert "quota" in data["message"].lower()


def test_generate_endpoint_rate_limit_429(monkeypatch: pytest.MonkeyPatch) -> None:
    def raise_rate_limit(_: str) -> str:
        raise AIProviderError(
            "AI service rate limit exceeded. Please wait a moment and try again.",
            status_code=429,
            error_code="rate_limit_exceeded",
        )

    monkeypatch.setattr(ai_routes, "generate_content", raise_rate_limit)

    response = client.post("/api/ai/generate", json={"prompt": "Draft a note"})

    assert response.status_code == 429
    data = response.json()
    assert data["status"] == "error"
    assert "rate limit exceeded" in data["message"].lower()


def test_ai_endpoints_use_ollama_without_openai_key(monkeypatch: pytest.MonkeyPatch) -> None:
    import httpx
    from backend.modules import ai_engine

    monkeypatch.setenv("AI_PROVIDER", "ollama")
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)

    monkeypatch.setattr(
        ai_engine.httpx,
        "post",
        lambda url, json, timeout: httpx.Response(
            status_code=200,
            json={"message": {"role": "assistant", "content": "Ollama route output"}},
            request=httpx.Request("POST", url),
        ),
    )

    sum_res = client.post("/api/ai/summarize", json={"text": "Long local document text."})
    assert sum_res.status_code == 200
    assert sum_res.json()["result"] == "Ollama route output"

    gen_res = client.post("/api/ai/generate", json={"prompt": "Write a short intro."})
    assert gen_res.status_code == 200
    assert gen_res.json()["result"] == "Ollama route output"
