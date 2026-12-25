"""API route tests for the AutoFlow AI Email Draft Generator endpoint."""

import pytest
from fastapi.testclient import TestClient

from backend.main import app
from backend.modules import email_generator
from backend.modules.ai_engine import (
    AIConfigurationError,
    AIProviderError,
    AITimeoutError,
)
from backend.routes import email_routes

client = TestClient(app)


# --- Successful Generation Tests ---


def test_generate_email_endpoint_professional_success(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        email_generator,
        "process_ai_request",
        lambda instructions, user_input: (
            "Subject: Request for Project Update\n\n"
            "Dear [Recipient Name],\n\n"
            "Could you please share an update on [Project Name] by [Date]?\n\n"
            "Best regards,\n[Your Name]"
        ),
    )

    response = client.post(
        "/api/email/generate",
        json={
            "description": "Ask for a project status update",
            "tone": "Professional",
            "recipient_context": "Project manager",
            "additional_instructions": "Keep it polite",
        },
    )

    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "success"
    assert data["subject"] == "Request for Project Update"
    assert "[Recipient Name]" in data["body"]
    assert data["tone"] == "Professional"
    assert "message" in data


def test_generate_email_endpoint_optional_fields_omitted(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        email_generator,
        "process_ai_request",
        lambda instructions, user_input: "Subject: Quick Check-In\n\nHi [Recipient Name],\n\nHope you are well.",
    )

    response = client.post(
        "/api/email/generate",
        json={"description": "Check in with a teammate"},
    )

    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "success"
    assert data["tone"] == "Professional"
    assert data["subject"] == "Quick Check-In"


@pytest.mark.parametrize("tone", ["Professional", "Formal", "Friendly", "Concise"])
def test_generate_email_endpoint_all_tones(monkeypatch: pytest.MonkeyPatch, tone: str) -> None:
    monkeypatch.setattr(
        email_generator,
        "process_ai_request",
        lambda instructions, user_input: f"Subject: {tone} Subject\n\nHello [Recipient Name], sample body.",
    )

    response = client.post(
        "/api/email/generate",
        json={"description": "Send a thank-you note", "tone": tone},
    )

    assert response.status_code == 200
    assert response.json()["tone"] == tone


# --- Validation & Error Handling Tests ---


def test_generate_email_endpoint_empty_description() -> None:
    response = client.post("/api/email/generate", json={"description": "   "})

    assert response.status_code == 400
    assert response.json()["status"] == "error"
    assert "empty" in response.json()["message"].lower()


def test_generate_email_endpoint_invalid_tone() -> None:
    response = client.post(
        "/api/email/generate",
        json={"description": "Send a follow-up", "tone": "sarcastic"},
    )

    assert response.status_code == 400
    assert response.json()["status"] == "error"
    assert "unsupported tone" in response.json()["message"].lower()


def test_generate_email_endpoint_missing_description() -> None:
    response = client.post("/api/email/generate", json={"tone": "Formal"})

    assert response.status_code == 422
    assert response.json()["status"] == "error"


def test_generate_email_endpoint_missing_api_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AI_PROVIDER", "openai")
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)

    response = client.post(
        "/api/email/generate",
        json={"description": "Ask for meeting confirmation"},
    )

    assert response.status_code == 503
    data = response.json()
    assert data["status"] == "error"
    assert "OPENAI_API_KEY" in data["message"]


def test_generate_email_endpoint_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    def raise_timeout(**_: object) -> object:
        raise AITimeoutError()

    monkeypatch.setattr(email_routes, "generate_email_draft", raise_timeout)

    response = client.post("/api/email/generate", json={"description": "Schedule a call"})

    assert response.status_code == 504
    assert response.json()["status"] == "error"


def test_generate_email_endpoint_rate_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    def raise_rate_limit(**_: object) -> object:
        raise AIProviderError("AI service rate limit exceeded. Please try again later.", status_code=429)

    monkeypatch.setattr(email_routes, "generate_email_draft", raise_rate_limit)

    response = client.post("/api/email/generate", json={"description": "Send an introduction"})

    assert response.status_code == 429
    assert response.json()["status"] == "error"


def test_generate_email_endpoint_missing_config_error(monkeypatch: pytest.MonkeyPatch) -> None:
    def raise_config(**_: object) -> object:
        raise AIConfigurationError("AI service is not configured.")

    monkeypatch.setattr(email_routes, "generate_email_draft", raise_config)

    response = client.post("/api/email/generate", json={"description": "Write a memo"})

    assert response.status_code == 503
    assert response.json()["status"] == "error"


def test_generate_email_endpoint_hides_unexpected_error_details(monkeypatch: pytest.MonkeyPatch) -> None:
    secret_text = "sk-do-not-leak-sensitive-body"

    def raise_unexpected(**_: object) -> object:
        raise RuntimeError(secret_text)

    monkeypatch.setattr(email_routes, "generate_email_draft", raise_unexpected)

    response = client.post("/api/email/generate", json={"description": "Write a status note"})

    assert response.status_code == 500
    assert response.json()["status"] == "error"
    assert secret_text not in response.json()["message"]


# --- Existing Foundation Regression Check ---


def test_existing_root_and_health_endpoints_work() -> None:
    assert client.get("/").status_code == 200
    assert client.get("/api/health").json() == {
        "status": "success",
        "message": "AutoFlow AI backend is running",
    }


def test_generate_email_endpoint_uses_ollama_without_openai_key(monkeypatch: pytest.MonkeyPatch) -> None:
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
                    "content": "Subject: Project Sync\n\nHi [Recipient Name],\n\nLet us sync on [Date].",
                }
            },
            request=httpx.Request("POST", url),
        ),
    )

    response = client.post(
        "/api/email/generate",
        json={"description": "Schedule a project sync", "tone": "Friendly"},
    )

    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "success"
    assert data["subject"] == "Project Sync"
    assert data["tone"] == "Friendly"
