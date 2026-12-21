"""
ARACHNOS / SPIDEY — Phase 2 Intelligence Engine V2 Automated Test Suite
"""

import asyncio
import json
import os
from typing import Any, AsyncGenerator, Dict, List, Optional

os.environ["HOST"] = "127.0.0.1"
os.environ["SPIDEY_ENV"] = "development"

import pytest
from fastapi.testclient import TestClient

import main
from core import memory
from core.config import settings
from core.llm import LLMProvider, LLMProviderError, LLMResponse, llm_manager
from core.orchestrator import orchestrator, task_manager
from core.sessions import SessionManager, session_manager
from core.tools import (
    ActionPermissionManager,
    PermissionLevel,
    ToolExecutor,
    ToolRegistry,
    ToolSpec,
)
from pydantic import BaseModel, Field


@pytest.fixture
def client():
    return TestClient(main.app)


def _auth_headers(client: TestClient) -> dict:
    tok = client.post("/api/auth/login", json={"password": settings.WEB_PASSWORD}).json()["token"]
    return {"Authorization": f"Bearer {tok}"}


# 1. Database migrations (idempotent v1 -> v2 on fresh SQLite DB)
def test_database_migrations_idempotent(tmp_path):
    db_file = tmp_path / "test_mem.db"
    conn_mgr = memory.DBConnection(db_path=db_file)
    v1 = memory.run_migrations(conn_mgr)
    v2 = memory.run_migrations(conn_mgr)
    assert v1 == 2
    assert v2 == 2
    tables = {
        r["name"]
        for r in conn_mgr.fetchall("SELECT name FROM sqlite_master WHERE type='table'")
    }
    assert {"conversations", "facts", "profile", "tasks", "sessions", "schema_migrations"} <= tables


# 2. Memory persistence, duplicate detection, CRUD, and context retrieval
def test_memory_crud_dedup_and_retrieval(client):
    headers = _auth_headers(client)
    unique_fact = "User's favorite Spider-Man suit is the Iron Spider v2"
    r1 = client.post(
        "/api/memory/fact",
        headers=headers,
        json={"fact": unique_fact, "category": "preference", "importance": 8},
    )
    assert r1.status_code == 200
    fid1 = r1.json()["id"]

    # Duplicate fact returns same ID
    r2 = client.post(
        "/api/memory/fact",
        headers=headers,
        json={"fact": "  " + unique_fact.lower() + "  ", "category": "preference", "importance": 9},
    )
    assert r2.status_code == 200
    assert r2.json()["id"] == fid1

    # Search finds it
    srch = client.get("/api/memory/search?q=Iron+Spider+suit&category=preference", headers=headers)
    assert srch.status_code == 200
    assert any(item["id"] == fid1 for item in srch.json()["results"])

    # Edit memory
    upd = client.put(
        f"/api/memory/fact/{fid1}",
        headers=headers,
        json={"fact": "User prefers the Symbiote suit", "importance": 10},
    )
    assert upd.status_code == 200

    # Categories endpoint
    cats = client.get("/api/memory/categories", headers=headers)
    assert cats.status_code == 200
    assert "preference" in cats.json()["categories"]

    # Delete memory
    d = client.delete(f"/api/memory/fact/{fid1}", headers=headers)
    assert d.status_code == 200


# 3. Session isolation & persistence
def test_session_isolation_and_restoration():
    sm = SessionManager(default_window=5)
    s_a = "test-sess-a"
    s_b = "test-sess-b"
    sm.delete_session(s_a, owner="alice")
    sm.delete_session(s_b, owner="bob")

    asyncio.run(sm.append_turn(s_a, "Hello from Alice", "Hi Alice", owner="alice"))
    asyncio.run(sm.append_turn(s_b, "Hello from Bob", "Hi Bob", owner="bob"))

    # Cross-owner access blocked
    with pytest.raises(PermissionError):
        sm.get_history(s_a, owner="bob")

    # Cache clear restores from DB cleanly
    sm._cache.clear()
    hist_a = sm.get_history(s_a, owner="alice")
    assert len(hist_a) == 2
    assert hist_a[0]["content"] == "Hello from Alice"

    sm.delete_session(s_a, owner="alice")
    sm.delete_session(s_b, owner="bob")


# 4. Tool argument validation & duplicate execution prevention
class _EchoParams(BaseModel):
    msg: str = Field(..., min_length=2)


def test_tool_validation_and_deduplication():
    reg = ToolRegistry()
    calls = {"count": 0}

    def _echo(p: _EchoParams) -> str:
        calls["count"] += 1
        return f"echo:{p.msg}"

    reg.register(
        ToolSpec(
            name="echo",
            description="Echo",
            param_model=_EchoParams,
            permission_level=PermissionLevel.SAFE_READ,
            handler=_echo,
        )
    )
    ex = ToolExecutor(reg, ActionPermissionManager(), dedup_ttl_seconds=30.0)

    # Invalid args rejected cleanly
    bad = asyncio.run(ex.execute("echo", {"msg": "x"}, session_id="s1"))
    assert bad.status == "error"
    assert "Invalid arguments" in (bad.error or "")

    # First valid call executes
    ok1 = asyncio.run(ex.execute("echo", {"msg": "hello"}, session_id="s1"))
    assert ok1.status == "success"
    assert ok1.output == "echo:hello"

    # Identical duplicate within TTL is skipped
    ok2 = asyncio.run(ex.execute("echo", {"msg": "hello"}, session_id="s1"))
    assert ok2.status == "duplicate_skipped"
    assert calls["count"] == 1


# 5. Structured tool selection via mocked LLM provider & provider failure handling
class _MockProvider(LLMProvider):
    name = "mock"

    def __init__(self, fail: bool = False):
        self.fail = fail
        self.calls = 0

    async def chat(
        self,
        messages: List[Dict[str, Any]],
        model: Optional[str] = None,
        max_tokens: int = 1024,
        tools: Optional[List[Dict[str, Any]]] = None,
        tool_choice: Optional[str] = None,
    ) -> LLMResponse:
        self.calls += 1
        if self.fail:
            raise LLMProviderError("mock", "Upstream rate limit", status_code=429, retryable=False)
        if tools and self.calls == 1:
            return LLMResponse(
                content="",
                model="mock-1",
                provider="mock",
                tool_calls=[
                    {
                        "id": "call_1",
                        "type": "function",
                        "function": {
                            "name": "list_reminders",
                            "arguments": json.dumps({}),
                        },
                    }
                ],
            )
        return LLMResponse(content="You have no pending reminders, boss.", model="mock-1", provider="mock")

    async def stream(
        self,
        messages: List[Dict[str, Any]],
        model: Optional[str] = None,
        max_tokens: int = 1024,
    ) -> AsyncGenerator[str, None]:
        yield "Mock stream"

    async def list_models(self) -> List[str]:
        return ["mock-1"]


def test_orchestrator_tool_selection_and_provider_failure(monkeypatch):
    mock_ok = _MockProvider(fail=False)
    monkeypatch.setattr(llm_manager, "_providers", {"groq": mock_ok})
    sid = "orch-test-session"
    session_manager.delete_session(sid, owner="owner")

    res = asyncio.run(orchestrator.run_turn("Check my reminders", session_id=sid, owner="owner", speak_reply=False))
    assert "no pending reminders" in res.reply.lower()
    assert res.actions and res.actions[0]["tool"] == "list_reminders"
    assert res.actions[0]["status"] == "success"

    # Provider failure must not leave orphaned user turn
    mock_fail = _MockProvider(fail=True)
    monkeypatch.setattr(llm_manager, "_providers", {"groq": mock_fail})
    before_turns = len(session_manager.get_history(sid, owner="owner"))
    with pytest.raises(LLMProviderError):
        asyncio.run(orchestrator.run_turn("Fail please", session_id=sid, owner="owner", speak_reply=False))
    after_turns = len(session_manager.get_history(sid, owner="owner"))
    assert after_turns == before_turns

    session_manager.delete_session(sid, owner="owner")


# 6. Task cancellation
def test_task_cancellation(monkeypatch):
    class _SlowProvider(_MockProvider):
        async def chat(self, *args, **kwargs):
            await asyncio.sleep(5)
            return LLMResponse(content="done", model="mock-1", provider="mock")

    monkeypatch.setattr(llm_manager, "_providers", {"groq": _SlowProvider()})
    with TestClient(main.app) as c:
        headers = _auth_headers(c)
        created = c.post("/api/task", headers=headers, json={"description": "Long background job"})
        assert created.status_code == 200
        tid = created.json()["id"]

        cancelled = c.post(f"/api/tasks/{tid}/cancel", headers=headers)
        assert cancelled.status_code == 200
        assert cancelled.json()["status"] == "cancelled"
