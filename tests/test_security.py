"""
ARACHNOS / SPIDEY — Phase 1 Automated Security Test Suite
"""

import os
from pathlib import Path

# Ensure deterministic localhost test configuration regardless of local .env
os.environ["HOST"] = "127.0.0.1"
os.environ["SPIDEY_ENV"] = "development"

import pytest
from fastapi.testclient import TestClient

import main
from core import auth
from core.config import Settings, settings
from core.tools import tool_executor
from modules import files, apps, automation


@pytest.fixture(autouse=True)
def reset_auth_state():
    auth._FAILED_LOGINS.clear()
    auth._REVOKED_JTIS.clear()
    yield
    auth._FAILED_LOGINS.clear()
    auth._REVOKED_JTIS.clear()


@pytest.fixture
def client():
    return TestClient(main.app)


def _login(client: TestClient) -> str:
    res = client.post("/api/auth/login", json={"password": settings.WEB_PASSWORD})
    assert res.status_code == 200
    return res.json()["token"]


# 1. Unauthorized endpoint access
@pytest.mark.parametrize(
    "method,path,body",
    [
        ("GET", "/api/status", None),
        ("GET", "/api/auth/check", None),
        ("POST", "/api/chat", {"message": "hi", "stream": False}),
        ("POST", "/api/task", {"description": "test"}),
        ("GET", "/api/tasks", None),
        ("DELETE", "/api/history", None),
        ("GET", "/api/memory/facts", None),
        ("GET", "/api/memory/profile", None),
        ("GET", "/api/memory/stats", None),
        ("GET", "/api/settings", None),
        ("POST", "/api/settings", {"OWNER_NAME": "Test"}),
        ("GET", "/api/files/search?q=test", None),
        ("GET", "/api/files/list", None),
        ("POST", "/api/apps/open", {"app": "notepad"}),
        ("GET", "/api/apps/list", None),
        ("GET", "/api/notion/search?q=test", None),
        ("GET", "/api/notion/databases", None),
        ("GET", "/api/vision/screenshot", None),
        ("POST", "/api/vision/analyze", None),
        ("POST", "/api/vision/consent", {"active": True}),
        ("POST", "/api/automation/type", {"text": "hi", "confirm": True}),
        ("GET", "/api/reminders/list", None),
        ("POST", "/api/reminders/add", {"title": "t", "time": "2026-12-31T00:00:00"}),
        ("POST", "/api/wake/trigger", {"triggered": True}),
        ("GET", "/api/wake/status", None),
        ("POST", "/api/voice/mute", None),
        ("POST", "/api/voice/unmute", None),
    ],
)
def test_protected_endpoints_reject_unauthenticated(client, method, path, body):
    res = client.request(method, path, json=body)
    assert res.status_code == 401


def test_public_endpoints_minimal_and_accessible(client):
    h = client.get("/health")
    assert h.status_code == 200
    assert h.json() == {"status": "online", "agent": "SPIDEY"}

    cfg = client.get("/api/auth/config")
    assert cfg.status_code == 200
    assert cfg.json() == {"requires_auth": True}

    # OpenAPI/Swagger must not be exposed
    assert client.get("/docs").status_code == 404
    assert client.get("/openapi.json").status_code == 404


# 2. Expired, invalid, revoked tokens & query-param rejection
def test_expired_invalid_and_revoked_tokens(client):
    expired = auth.create_access_token({"sub": "tester"}, expires_in_seconds=-10)
    assert client.get("/api/status", headers={"Authorization": f"Bearer {expired}"}).status_code == 401

    assert client.get("/api/status", headers={"Authorization": "Bearer invalid.jwt.token"}).status_code == 401

    valid = _login(client)
    # Token in URL query param must be rejected
    assert client.get(f"/api/status?access_token={valid}").status_code == 401
    # Token in Authorization header succeeds
    assert client.get("/api/status", headers={"Authorization": f"Bearer {valid}"}).status_code == 200

    # Logout revokes token
    out = client.post("/api/auth/logout", headers={"Authorization": f"Bearer {valid}"})
    assert out.status_code == 200
    assert client.get("/api/status", headers={"Authorization": f"Bearer {valid}"}).status_code == 401


# 3. Brute-force protection
def test_login_brute_force_rate_limit(client):
    for _ in range(auth.MAX_LOGIN_ATTEMPTS):
        res = client.post("/api/auth/login", json={"password": "wrong-password"})
        assert res.status_code == 401

    blocked = client.post("/api/auth/login", json={"password": "wrong-password"})
    assert blocked.status_code == 429
    assert "Retry-After" in blocked.headers


# 4. CORS restrictions
def test_cors_blocks_untrusted_origin_and_allows_local(client):
    evil = client.options(
        "/api/auth/config",
        headers={"Origin": "https://evil.example.com", "Access-Control-Request-Method": "GET"},
    )
    assert evil.headers.get("access-control-allow-origin") is None

    allowed_origin = settings.CORS_ORIGINS[0]
    ok = client.options(
        "/api/auth/config",
        headers={"Origin": allowed_origin, "Access-Control-Request-Method": "GET"},
    )
    assert ok.headers.get("access-control-allow-origin") == allowed_origin


# 5. XSS payload handling in frontend
def test_frontend_xss_sanitization_present():
    html = Path("ui/index.html").read_text(encoding="utf-8")
    js = Path("ui/app.js").read_text(encoding="utf-8")
    assert "dompurify" in html.lower()
    assert "DOMPurify.sanitize" in js
    assert "escapeHtml(" in js
    assert "javascript:" not in js or "ALLOWED_URI_REGEXP" in js


# 6. Path traversal & URL validation
def test_path_traversal_and_url_validation():
    assert "[DENIED]" in files.read_file("../../../../etc/passwd")
    assert "[DENIED]" in files.open_file("../../../../Windows/System32/drivers/etc/hosts")
    assert "[DENIED]" in files.search_files("secret", folder="C:/Windows")
    assert "[DENIED]" in apps.open_url("file:///C:/Windows/System32/cmd.exe")
    assert "[DENIED]" in apps.open_url("javascript:alert(1)")


# 7. Unauthorized / unconsented screen capture
def test_screen_capture_requires_auth_and_consent(client, monkeypatch):
    assert client.get("/api/vision/screenshot").status_code == 401

    import modules.vision as vision_mod
    monkeypatch.setattr(vision_mod, "capture_screen_bytes", lambda **kwargs: b"\xff\xd8\xff\xd9")

    tok = _login(client)
    headers = {"Authorization": f"Bearer {tok}"}

    # Without explicit consent -> 403
    client.post("/api/vision/consent", headers=headers, json={"active": False})
    assert client.get("/api/vision/screenshot", headers=headers).status_code == 403
    assert client.post("/api/vision/analyze", headers=headers).status_code == 403

    # With explicit consent -> 200
    assert client.post("/api/vision/consent", headers=headers, json={"active": True}).status_code == 200
    shot = client.get("/api/vision/screenshot", headers=headers)
    assert shot.status_code == 200
    assert shot.headers["content-type"].startswith("image/jpeg")

    # Stopping consent immediately blocks screenshots
    assert client.post("/api/vision/consent", headers=headers, json={"active": False}).status_code == 200
    assert client.get("/api/vision/screenshot", headers=headers).status_code == 403


# 8. Dangerous automation requests
def test_dangerous_automation_requires_confirmation_and_escapes():
    import asyncio
    res = asyncio.run(tool_executor.execute("type_text", {"text": "rm -rf /"}, confirmed=False, deduplicate=False))
    assert res.status == "confirmation_required"
    assert "CONFIRMATION REQUIRED" in res.output

    escaped = automation._escape_sendkeys("100% + ^(test) ~ [a]{b}")
    assert escaped == "100{%} {+} {^}{(}test{)} {~} {[}a{]}{{}" + "b{}}"


def test_automation_endpoint_requires_confirm(client):
    tok = _login(client)
    res = client.post(
        "/api/automation/type",
        headers={"Authorization": f"Bearer {tok}"},
        json={"text": "hello"},
    )
    assert res.status_code == 403


# 9. Missing production / LAN secrets fail closed
def test_missing_production_and_lan_secrets_fail_closed(monkeypatch):
    monkeypatch.setenv("SPIDEY_ENV", "production")
    monkeypatch.setenv("WEB_PASSWORD", "")
    monkeypatch.setenv("SECRET_KEY", "")
    prod_settings = Settings()
    with pytest.raises(RuntimeError):
        prod_settings.validate_security_config()

    monkeypatch.setenv("SPIDEY_ENV", "development")
    monkeypatch.setenv("HOST", "0.0.0.0")
    monkeypatch.setenv("WEB_PASSWORD", "spidey123")
    monkeypatch.setenv("SECRET_KEY", "a" * 64)
    lan_settings = Settings()
    with pytest.raises(RuntimeError):
        lan_settings.validate_security_config()
