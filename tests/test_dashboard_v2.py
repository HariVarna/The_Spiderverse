"""
ARACHNOS / SPIDEY — Phase 4 Dashboard V2 Automated Test Suite
"""

import os
from pathlib import Path

os.environ["HOST"] = "127.0.0.1"
os.environ["SPIDEY_ENV"] = "development"

import pytest
from fastapi.testclient import TestClient

import main
from core.config import settings


@pytest.fixture
def client():
    return TestClient(main.app)


def _auth_headers(client: TestClient) -> dict:
    tok = client.post("/api/auth/login", json={"password": settings.WEB_PASSWORD}).json()["token"]
    return {"Authorization": f"Bearer {tok}"}


def test_integrations_status_requires_auth_and_hides_secrets(client):
    assert client.get("/api/integrations/status").status_code == 401

    res = client.get("/api/integrations/status", headers=_auth_headers(client))
    assert res.status_code == 200
    data = res.json()
    assert {"groq", "elevenlabs", "tavily", "telegram", "notion", "wake"} <= set(data.keys())

    # Ensure no raw secret values appear in response
    serialized = str(data)
    for secret in [settings.GROQ_API_KEY, settings.ELEVENLABS_API_KEY, settings.TAVILY_API_KEY, settings.NOTION_TOKEN, settings.TELEGRAM_BOT_TOKEN]:
        if secret:
            assert secret not in serialized


def test_static_dashboard_assets_served(client):
    for path in ["/", "/static/style.css", "/static/api.js", "/static/app.js"]:
        r = client.get(path)
        assert r.status_code == 200, path


def test_dashboard_workspaces_and_xss_safety():
    html = Path("ui/index.html").read_text(encoding="utf-8")
    api_js = Path("ui/api.js").read_text(encoding="utf-8")
    app_js = Path("ui/app.js").read_text(encoding="utf-8")

    for panel_id in ["panel-overview", "panel-chat", "panel-memory", "panel-automation", "panel-tasks", "panel-integrations", "panel-settings"]:
        assert panel_id in html

    assert "/static/api.js" in html
    assert "class SpideyAPI" in api_js
    assert "DOMPurify.sanitize" in app_js
    assert "escapeHtml(" in app_js
    assert "api.visionConsent" in app_js
    assert "api.automationType" in app_js
