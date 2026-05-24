"""
SPIDEY — Memory System (Phase 2)
Persistent memory using SQLite + simple vector similarity (no Rust deps)
Works on Python 3.14+
"""

import json
import math
import sqlite3
import hashlib
import re
from datetime import datetime
from pathlib import Path

from core.config import settings

# ── Paths ──────────────────────────────────────────────────────────────────────
DATA_DIR = settings.BASE_DIR / "data"
DATA_DIR.mkdir(parents=True, exist_ok=True)
MEMORY_DB = DATA_DIR / "memory.db"

# ── DB setup ───────────────────────────────────────────────────────────────────
def _get_conn():
    conn = sqlite3.connect(MEMORY_DB)
    conn.row_factory = sqlite3.Row
    return conn

def _init_db():
    conn = _get_conn()
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS conversations (
            id TEXT PRIMARY KEY,
            user_msg TEXT,
            ai_msg TEXT,
            combined TEXT,
            created_at TEXT
        );
        CREATE TABLE IF NOT EXISTS facts (
            id TEXT PRIMARY KEY,
            fact TEXT,
            category TEXT,
            created_at TEXT
        );
        CREATE TABLE IF NOT EXISTS profile (
            key TEXT PRIMARY KEY,
            value TEXT,
            updated_at TEXT
        );
    """)
    conn.commit()
    conn.close()

_init_db()

# ── Simple keyword similarity (no ML deps needed) ──────────────────────────────
def _tokenize(text: str) -> set:
    return set(re.findall(r'\b\w+\b', text.lower()))

def _similarity(a: str, b: str) -> float:
    ta, tb = _tokenize(a), _tokenize(b)
    if not ta or not tb:
        return 0.0
    intersection = len(ta & tb)
    union = len(ta | tb)
    return intersection / union  # Jaccard similarity

# ── Conversation memory ────────────────────────────────────────────────────────
def save_conversation(user_msg: str, ai_msg: str):
    ts = datetime.now().isoformat()
    doc_id = hashlib.md5(f"{ts}{user_msg}".encode()).hexdigest()
    combined = f"User: {user_msg}\nSpidey: {ai_msg}"
    conn = _get_conn()
    conn.execute(
        "INSERT OR IGNORE INTO conversations (id, user_msg, ai_msg, combined, created_at) VALUES (?,?,?,?,?)",
        (doc_id, user_msg, ai_msg, combined, ts)
    )
    conn.commit()
    conn.close()

def recall_relevant(query: str, n: int = 3) -> str:
    conn = _get_conn()
    rows = conn.execute(
        "SELECT combined, created_at FROM conversations ORDER BY created_at DESC LIMIT 50"
    ).fetchall()
    conn.close()
    if not rows:
        return ""
    scored = sorted(rows, key=lambda r: _similarity(query, r["combined"]), reverse=True)
    top = scored[:n]
    return "\n---\n".join([f"[{r['created_at'][:10]}] {r['combined']}" for r in top])

# ── Facts ──────────────────────────────────────────────────────────────────────
def save_fact(fact: str, category: str = "general") -> str:
    ts = datetime.now().isoformat()
    fact_id = hashlib.md5(f"{ts}{fact}".encode()).hexdigest()
    conn = _get_conn()
    conn.execute(
        "INSERT OR IGNORE INTO facts (id, fact, category, created_at) VALUES (?,?,?,?)",
        (fact_id, fact, category, ts)
    )
    conn.commit()
    conn.close()
    return fact_id

def recall_facts(query: str = None, n: int = 5) -> list[dict]:
    conn = _get_conn()
    rows = conn.execute("SELECT fact, category, created_at FROM facts ORDER BY created_at DESC").fetchall()
    conn.close()
    if not rows:
        return []
    if query:
        scored = sorted(rows, key=lambda r: _similarity(query, r["fact"]), reverse=True)
        rows = scored[:n]
    else:
        rows = rows[:n]
    return [{"fact": r["fact"], "category": r["category"], "timestamp": r["created_at"][:10]} for r in rows]

def get_all_facts() -> list[dict]:
    conn = _get_conn()
    rows = conn.execute("SELECT fact, category, created_at FROM facts ORDER BY created_at DESC").fetchall()
    conn.close()
    return [{"fact": r["fact"], "category": r["category"], "timestamp": r["created_at"][:10]} for r in rows]

# ── Profile ────────────────────────────────────────────────────────────────────
def set_profile(key: str, value: str):
    conn = _get_conn()
    conn.execute(
        "INSERT OR REPLACE INTO profile (key, value, updated_at) VALUES (?,?,?)",
        (key, value, datetime.now().isoformat())
    )
    conn.commit()
    conn.close()

def get_profile(key: str, default: str = "") -> str:
    conn = _get_conn()
    row = conn.execute("SELECT value FROM profile WHERE key=?", (key,)).fetchone()
    conn.close()
    return row["value"] if row else default

def get_full_profile() -> dict:
    conn = _get_conn()
    rows = conn.execute("SELECT key, value, updated_at FROM profile").fetchall()
    conn.close()
    return {r["key"]: {"value": r["value"], "updated": r["updated_at"][:10]} for r in rows}

# ── Context builder ────────────────────────────────────────────────────────────
def build_memory_context(user_message: str) -> str:
    parts = []
    relevant = recall_relevant(user_message, n=3)
    if relevant:
        parts.append(f"[RELEVANT PAST CONVERSATIONS]\n{relevant}")
    facts = recall_facts(user_message, n=4)
    if facts:
        lines = "\n".join([f"- [{f['category']}] {f['fact']}" for f in facts])
        parts.append(f"[KNOWN FACTS ABOUT OWNER]\n{lines}")
    profile = get_full_profile()
    if profile:
        lines = "\n".join([f"- {k}: {v['value']}" for k, v in profile.items()])
        parts.append(f"[OWNER PROFILE]\n{lines}")
    return "\n\n".join(parts)

# ── Stats ──────────────────────────────────────────────────────────────────────
def get_stats() -> dict:
    conn = _get_conn()
    convs = conn.execute("SELECT COUNT(*) FROM conversations").fetchone()[0]
    facts = conn.execute("SELECT COUNT(*) FROM facts").fetchone()[0]
    prof  = conn.execute("SELECT COUNT(*) FROM profile").fetchone()[0]
    conn.close()
    return {"conversations": convs, "facts": facts, "profile_keys": prof}
