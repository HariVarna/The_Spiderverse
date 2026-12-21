"""
ARACHNOS / SPIDEY — Phase 5 Integration, File, Provider & Reliability Test Suite
All external services are mocked; zero paid keys or live inference required.
"""

import asyncio
import os
from pathlib import Path

os.environ["HOST"] = "127.0.0.1"
os.environ["SPIDEY_ENV"] = "development"

import httpx
import pytest

from core import diagnostics, logging_config
from core.llm import LLMProviderError, OpenAICompatibleProvider, llm_manager
from modules import files, telegram_bot


# 1. Telegram integration tests (mocked)
def test_telegram_commands_and_auth_fail_closed(monkeypatch):
    sent = []
    monkeypatch.setattr(telegram_bot, "_send", lambda cid, txt: sent.append((cid, txt)))

    def _fake_fetch(endpoint, method="GET", payload=None):
        if endpoint == "/status":
            return 200, {"model": "test-model", "uptime": "00:05h", "memory": {"conversations": 3}, "queue_depth": 0}
        if endpoint == "/memory/facts":
            return 200, {"facts": [{"category": "fact", "fact": "Likes coffee"}]}
        if endpoint == "/history" and method == "DELETE":
            return 200, {"status": "cleared"}
        if endpoint == "/chat":
            return 200, {"response": "Hey boss!"}
        return 404, {"error": "not found"}

    monkeypatch.setattr(telegram_bot, "_fetch_spidey", _fake_fetch)

    telegram_bot._handle_command(123, "/start")
    telegram_bot._handle_command(123, "/status")
    telegram_bot._handle_command(123, "/memory")
    telegram_bot._handle_command(123, "/clear")
    telegram_bot._handle_command(123, "hello spidey")

    texts = [t for _, t in sent]
    assert any("Spidey online" in t for t in texts)
    assert any("test-model" in t for t in texts)
    assert any("Likes coffee" in t for t in texts)
    assert any("Session cleared" in t for t in texts)
    assert any("Hey boss!" in t for t in texts)

    # Disabled cleanly when ALLOWED_ID is 0
    monkeypatch.setattr(telegram_bot, "TOKEN", "fake-token")
    monkeypatch.setattr(telegram_bot, "ALLOWED_ID", 0)
    assert telegram_bot.start_telegram_bot() is None


# 2. File access tests with temporary whitelisted folder
def test_file_access_in_whitelisted_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(files, "WHITELIST", [tmp_path])
    sample = tmp_path / "notes.txt"
    sample.write_text("Spidey test note", encoding="utf-8")

    found = files.search_files("notes", folder=str(tmp_path))
    assert "notes.txt" in found

    content = files.read_file(str(sample))
    assert "Spidey test note" in content

    info = files.get_file_info(str(sample))
    assert "notes.txt" in info

    # Outside whitelist remains denied
    outside = tmp_path.parent / "outside.txt"
    assert "[DENIED]" in files.read_file(str(outside))


# 3. AI Provider retry, error normalization & model listing
def test_llm_provider_retries_and_error_normalization(monkeypatch):
    attempts = {"n": 0}

    class _FakeResp:
        def __init__(self, status_code, data):
            self.status_code = status_code
            self._data = data
            self.text = str(data)

        def json(self):
            return self._data

    class _FakeAsyncClient:
        def __init__(self, *a, **kw):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def post(self, url, headers=None, json=None):
            attempts["n"] += 1
            if attempts["n"] == 1:
                return _FakeResp(503, {"error": {"message": "Temporary unavailable"}})
            return _FakeResp(200, {"model": "m1", "choices": [{"message": {"content": "Recovered!"}}]})

        async def get(self, url, headers=None):
            return _FakeResp(200, {"data": [{"id": "m1"}, {"id": "m2"}]})

    monkeypatch.setattr(httpx, "AsyncClient", _FakeAsyncClient)
    prov = OpenAICompatibleProvider(
        name="testprov",
        base_url="https://api.example.com/v1",
        api_key_getter=lambda: "test-key",
        default_model_getter=lambda: "m1",
        max_retries=1,
    )

    resp = asyncio.run(prov.chat([{"role": "user", "content": "hi"}]))
    assert resp.content == "Recovered!"
    assert attempts["n"] == 2

    models = asyncio.run(prov.list_models())
    assert models == ["m1", "m2"]

    with pytest.raises(LLMProviderError):
        llm_manager.get("nonexistent-provider")


# 4. Logging redaction & diagnostics
def test_logging_redaction_and_diagnostics():
    raw = "Authorization: Bearer eyJhbGciOiJIUzI1NiJ9.abc.def key=gsk_abcdefghijklmnopqrstuvwxyz123456 password=mysecret"
    redacted = logging_config.redact_secrets(raw)
    assert "eyJhbGciOiJIUzI1NiJ9" not in redacted
    assert "gsk_abcdefghijklmnopqrstuvwxyz123456" not in redacted
    assert "mysecret" not in redacted
    assert "[REDACTED]" in redacted

    diag = diagnostics.run_diagnostics()
    assert diag["schema_version"] >= 2
    assert "dependencies" in diag
    assert "integrations_configured" in diag
