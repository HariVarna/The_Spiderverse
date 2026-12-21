"""
ARACHNOS — Conversation & Session Manager
Replaces shared global conversation_history with isolated, persistent sessions.
"""

import asyncio
from datetime import datetime
from typing import Any, Dict, List, Optional

from core.memory import (
    USE_POSTGRES,
    db,
    delete_session_conversations,
    get_session_conversations,
    save_conversation,
)


class SessionManager:
    """Manages isolated conversation sessions with DB persistence and context windows."""

    def __init__(self, default_window: int = 12):
        self.default_window = default_window
        self._cache: Dict[str, List[Dict[str, str]]] = {}
        self._lock = asyncio.Lock()

    def ensure_session(self, session_id: str, owner: str = "owner", title: str = "Terminal Session") -> Dict[str, Any]:
        row = db.fetchone("SELECT id, title, owner, summary, created_at, updated_at FROM sessions WHERE id=?", (session_id,))
        if row:
            if row["owner"] and owner and row["owner"] != owner:
                raise PermissionError(f"Session '{session_id}' belongs to another client.")
            return row

        now = datetime.now().isoformat()
        if USE_POSTGRES:
            q = (
                "INSERT INTO sessions (id, title, owner, summary, created_at, updated_at) "
                "VALUES (?,?,?,?,?,?) ON CONFLICT (id) DO NOTHING"
            )
        else:
            q = (
                "INSERT OR IGNORE INTO sessions (id, title, owner, summary, created_at, updated_at) "
                "VALUES (?,?,?,?,?,?)"
            )
        db.execute(q, (session_id, title, owner, "", now, now))
        return {
            "id": session_id,
            "title": title,
            "owner": owner,
            "summary": "",
            "created_at": now,
            "updated_at": now,
        }

    def get_history(self, session_id: str = "default", owner: str = "owner", window: Optional[int] = None) -> List[Dict[str, str]]:
        self.ensure_session(session_id, owner=owner)
        win = window or self.default_window
        if session_id not in self._cache:
            rows = get_session_conversations(session_id=session_id, limit=win)
            turns: List[Dict[str, str]] = []
            for r in rows:
                turns.append({"role": "user", "content": r["user_msg"]})
                turns.append({"role": "assistant", "content": r["ai_msg"]})
            self._cache[session_id] = turns
        return list(self._cache[session_id][-(win * 2):])

    async def append_turn(self, session_id: str, user_msg: str, ai_msg: str, owner: str = "owner") -> None:
        async with self._lock:
            self.ensure_session(session_id, owner=owner)
            if session_id not in self._cache:
                self.get_history(session_id, owner=owner)
            self._cache[session_id].append({"role": "user", "content": user_msg})
            self._cache[session_id].append({"role": "assistant", "content": ai_msg})
            # Keep bounded in-memory window
            max_msgs = self.default_window * 2
            if len(self._cache[session_id]) > max_msgs:
                self._cache[session_id] = self._cache[session_id][-max_msgs:]
            save_conversation(user_msg, ai_msg, session_id=session_id)
            db.execute("UPDATE sessions SET updated_at=? WHERE id=?", (datetime.now().isoformat(), session_id))

    def get_summary(self, session_id: str, owner: str = "owner") -> str:
        meta = self.ensure_session(session_id, owner=owner)
        return meta.get("summary") or ""

    def update_summary(self, session_id: str, summary: str, owner: str = "owner") -> None:
        self.ensure_session(session_id, owner=owner)
        db.execute(
            "UPDATE sessions SET summary=?, updated_at=? WHERE id=?",
            (summary[:1500], datetime.now().isoformat(), session_id),
        )

    def clear_session(self, session_id: str, owner: str = "owner") -> None:
        self.ensure_session(session_id, owner=owner)
        self._cache.pop(session_id, None)
        delete_session_conversations(session_id)

    def delete_session(self, session_id: str, owner: str = "owner") -> bool:
        row = db.fetchone("SELECT id, owner FROM sessions WHERE id=?", (session_id,))
        if not row:
            return False
        if row["owner"] and owner and row["owner"] != owner:
            raise PermissionError(f"Session '{session_id}' belongs to another client.")
        self._cache.pop(session_id, None)
        delete_session_conversations(session_id)
        db.execute("DELETE FROM sessions WHERE id=?", (session_id,))
        return True

    def list_sessions(self, owner: str = "owner") -> List[Dict[str, Any]]:
        return db.fetchall(
            "SELECT id, title, owner, summary, created_at, updated_at FROM sessions "
            "WHERE owner=? ORDER BY updated_at DESC",
            (owner,),
        )


session_manager = SessionManager()
