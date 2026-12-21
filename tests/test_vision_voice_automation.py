"""
ARACHNOS / SPIDEY — Phase 3 Vision, Automation & Voice V2 Automated Test Suite
"""

import os
import time

os.environ["HOST"] = "127.0.0.1"
os.environ["SPIDEY_ENV"] = "development"

import pytest
from fastapi.testclient import TestClient

import main
from core import voice
from core.config import settings
from modules import automation, vision, wake


@pytest.fixture
def client():
    return TestClient(main.app)


def _auth_headers(client: TestClient) -> dict:
    tok = client.post("/api/auth/login", json={"password": settings.WEB_PASSWORD}).json()["token"]
    return {"Authorization": f"Bearer {tok}"}


# 1. Vision never returns a fake screenshot when capture fails
def test_vision_no_fake_screenshot_on_failure(client, monkeypatch):
    headers = _auth_headers(client)
    client.post("/api/vision/consent", headers=headers, json={"active": True, "mode": "full"})

    def _fail_capture(**kwargs):
        raise vision.ScreenCaptureError("Headless or missing Pillow/mss")

    monkeypatch.setattr(vision, "capture_screen_bytes", _fail_capture)
    res = client.get("/api/vision/screenshot", headers=headers)
    assert res.status_code == 503
    assert "Headless" in res.json()["detail"]

    # Clean up consent
    client.post("/api/vision/consent", headers=headers, json={"active": False})


# 2. Partial-screen region consent configuration
def test_vision_partial_region_consent(client):
    headers = _auth_headers(client)
    res = client.post(
        "/api/vision/consent",
        headers=headers,
        json={"active": True, "mode": "region", "monitor": 1, "region": {"x": 10, "y": 20, "width": 300, "height": 200}},
    )
    assert res.status_code == 200
    data = res.json()
    assert data["screen_consent"] is True
    assert data["config"]["mode"] == "region"
    assert data["config"]["region"]["width"] == 300
    client.post("/api/vision/consent", headers=headers, json={"active": False})


# 3. Computer interaction permissions, timeouts, logging, and platform adapter behavior
class _FakeAdapter(automation.PlatformAdapter):
    name = "fake"

    def detect_capabilities(self):
        return {"platform": "FakeOS", "window_awareness": True, "mouse_control": True, "keyboard_input": True}

    def get_active_window(self):
        return "Terminal"

    def list_windows(self):
        return ["Terminal", "Editor"]

    def move_mouse(self, x, y):
        return f"Moved to {x},{y}"

    def click_mouse(self, x, y, button="left", clicks=1):
        return f"Clicked {button}"

    def type_text(self, text, delay=0.02):
        time.sleep(0.3)
        return f"Typed {len(text)}"

    def press_hotkey(self, keys):
        return f"Hotkey {keys}"


def test_automation_permissions_timeout_and_logging():
    svc = automation.ComputerInteractionService(adapter=_FakeAdapter())

    # Read-only succeeds without confirmation
    ro = svc.execute("get_active_window", confirmed=False)
    assert ro.ok is True
    assert ro.data == "Terminal"

    # Reversible succeeds without confirmation
    rev = svc.execute("move_mouse", {"x": 10, "y": 20}, confirmed=False)
    assert rev.ok is True

    # Sensitive & Destructive require confirmation
    sens = svc.execute("click_mouse", {"x": 10, "y": 20}, confirmed=False)
    assert sens.ok is False and sens.requires_confirmation is True

    dest = svc.execute("press_hotkey", {"keys": ["ctrl", "c"]}, confirmed=False)
    assert dest.ok is False and dest.requires_confirmation is True

    # Timeout enforced
    to = svc.execute("type_text", {"text": "slow"}, confirmed=True, timeout=0.05)
    assert to.ok is False
    assert "timed out" in to.message.lower()

    # Execution log populated
    assert len(svc.get_execution_log()) >= 5


def test_linux_adapter_reports_unavailable_cleanly(monkeypatch):
    linux = automation.LinuxAdapter()
    monkeypatch.setattr(automation.shutil, "which", lambda _cmd: None)
    caps = linux.detect_capabilities()
    assert caps["platform"] == "Linux"
    assert caps["xdotool_available"] is False
    with pytest.raises(RuntimeError):
        linux.get_active_window()


# 4. Voice Engine V2: provider fallback, mute, interruption, and STT dedup
def test_voice_fallback_mute_and_interruption(monkeypatch):
    calls = []

    class _FailTTS(voice.TTSProvider):
        name = "elevenlabs"
        def is_available(self): return True
        def synthesize_and_play(self, text):
            calls.append("elevenlabs_fail")
            return False

    class _OkTTS(voice.TTSProvider):
        name = "piper"
        def is_available(self): return True
        def synthesize_and_play(self, text):
            calls.append("piper_ok")
            return True

    monkeypatch.setitem(voice._PROVIDERS, "elevenlabs", _FailTTS())
    monkeypatch.setitem(voice._PROVIDERS, "piper", _OkTTS())

    voice.set_muted(False)
    voice.speak("Hello boss", provider="auto")
    time.sleep(0.15)
    assert "elevenlabs_fail" in calls
    assert "piper_ok" in calls

    # Stop speaking sets interrupt event
    voice.stop_speaking()
    assert voice._INTERRUPT_EVENT.is_set()

    # Mute suppresses playback
    calls.clear()
    voice.set_muted(True)
    voice.speak("Should not play")
    time.sleep(0.05)
    assert calls == []
    voice.set_muted(False)


def test_wake_transcript_deduplication():
    t0 = 1000.0
    assert wake.is_duplicate_transcript("Hey Spidey", now=t0) is False
    assert wake.is_duplicate_transcript("  hey spidey ", now=t0 + 1.0) is True
    assert wake.is_duplicate_transcript("Hey Spidey", now=t0 + 4.0) is False


def test_voice_and_automation_endpoints(client):
    headers = _auth_headers(client)
    assert client.get("/api/voice/status", headers=headers).status_code == 200
    assert client.post("/api/voice/stop", headers=headers).status_code == 200
    assert client.get("/api/automation/capabilities", headers=headers).status_code == 200
    assert client.get("/api/automation/log", headers=headers).status_code == 200
    assert client.post("/api/automation/execute", headers=headers, json={"action": "click_mouse", "confirm": False}).status_code == 403
