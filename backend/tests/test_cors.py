"""Tests verifying CORS headers and preflight handling for AutoFlow AI."""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.config import _parse_origins, settings
from backend.main import app
from backend.models import database

ALLOWED_FRONTEND_ORIGINS = [
    "http://127.0.0.1:5500",
    "http://localhost:5500",
]

client = TestClient(app)


@pytest.fixture(autouse=True)
def _temp_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Use an isolated temporary SQLite database for history CORS checks."""
    db_url = f"sqlite:///{(tmp_path / 'cors_test.db').as_posix()}"
    monkeypatch.setenv("DATABASE_URL", db_url)
    database.configure_database(db_url)
    database.init_db()
    yield
    database.configure_database(None)


def test_config_includes_required_frontend_origins() -> None:
    assert "http://127.0.0.1:5500" in settings.allowed_origins
    assert "http://localhost:5500" in settings.allowed_origins
    assert "*" not in settings.allowed_origins


def test_parse_origins_preserves_required_origins_when_env_omits_them() -> None:
    parsed = _parse_origins("http://127.0.0.1:8000,http://localhost:8000")
    assert "http://127.0.0.1:8000" in parsed
    assert "http://localhost:8000" in parsed
    assert "http://127.0.0.1:5500" in parsed
    assert "http://localhost:5500" in parsed


def test_parse_origins_keeps_wildcard_exclusive() -> None:
    assert _parse_origins("*") == ["*"]


@pytest.mark.parametrize("origin", ALLOWED_FRONTEND_ORIGINS)
def test_health_endpoint_returns_cors_headers(origin: str) -> None:
    response = client.get("/api/health", headers={"Origin": origin})

    assert response.status_code == 200
    assert response.headers.get("access-control-allow-origin") == origin
    assert response.headers.get("access-control-allow-credentials") == "true"


@pytest.mark.parametrize("origin", ALLOWED_FRONTEND_ORIGINS)
def test_history_endpoint_returns_cors_headers(origin: str) -> None:
    response = client.get("/api/history", headers={"Origin": origin})

    assert response.status_code == 200
    assert response.headers.get("access-control-allow-origin") == origin
    assert response.headers.get("access-control-allow-credentials") == "true"


@pytest.mark.parametrize("origin", ALLOWED_FRONTEND_ORIGINS)
@pytest.mark.parametrize(
    ("path", "method"),
    [
        ("/api/health", "GET"),
        ("/api/history", "GET"),
        ("/api/ai/summarize", "POST"),
    ],
)
def test_options_preflight_requests_succeed(origin: str, path: str, method: str) -> None:
    response = client.options(
        path,
        headers={
            "Origin": origin,
            "Access-Control-Request-Method": method,
            "Access-Control-Request-Headers": "Content-Type",
        },
    )

    assert response.status_code == 200
    assert response.headers.get("access-control-allow-origin") == origin
    assert response.headers.get("access-control-allow-credentials") == "true"
    assert method in response.headers.get("access-control-allow-methods", "")


def test_disallowed_origin_is_not_echoed() -> None:
    response = client.get("/api/health", headers={"Origin": "http://malicious.example.com"})

    assert response.status_code == 200
    assert "access-control-allow-origin" not in response.headers
