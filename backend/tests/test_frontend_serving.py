"""Tests for serving the frontend dashboard, static assets, and Render cloud AI fallback."""

import pytest
from fastapi.testclient import TestClient

from backend.main import app

client = TestClient(app)


def test_root_serves_frontend_dashboard_html() -> None:
    response = client.get("/")

    assert response.status_code == 200
    assert "text/html" in response.headers.get("content-type", "")
    assert "AutoFlow AI" in response.text
    assert 'href="css/style.css"' in response.text
    assert 'src="js/api.js"' in response.text


def test_frontend_css_asset_loads() -> None:
    response = client.get("/css/style.css")

    assert response.status_code == 200
    assert "text/css" in response.headers.get("content-type", "")
    assert "--sidebar-bg" in response.text


@pytest.mark.parametrize(
    "asset_path",
    [
        "/js/api.js",
        "/js/app.js",
        "/js/dashboard.js",
        "/js/ai.js",
        "/js/pdf.js",
        "/js/excel.js",
        "/js/files.js",
        "/js/email.js",
        "/js/history.js",
    ],
)
def test_frontend_js_assets_load(asset_path: str) -> None:
    response = client.get(asset_path)

    assert response.status_code == 200
    assert "javascript" in response.headers.get("content-type", "").lower()


def test_health_endpoint_returns_json() -> None:
    response = client.get("/api/health")

    assert response.status_code == 200
    assert response.json() == {
        "status": "success",
        "message": "AutoFlow AI backend is running",
    }


def test_render_cloud_without_ai_key_returns_safe_503(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RENDER", "true")
    monkeypatch.delenv("AI_PROVIDER", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)

    response = client.post("/api/ai/generate", json={"prompt": "Hello world"})

    assert response.status_code == 503
    data = response.json()
    assert data["status"] == "error"
    assert "cloud deployment" in data["message"].lower()
