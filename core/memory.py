"""
SPIDEY — Memory System (Phase 5 — Cloud Sync)
Supports both local SQLite and Cloud PostgreSQL / Supabase
"""

import json
import math
import sqlite3
import hashlib
import re
import os
from datetime import datetime
from pathlib import Path
from typing import List, Dict, Any

from core.config import settings

# ── Database Driver Detection ──────────────────────────────────────────────────
USE_POSTGRES = False
psycopg2 = None

if settings.DATABASE_URL and (settings.DATABASE_URL.startswith("postgres://") or settings.DATABASE_URL.startswith("postgresql://")):
    try:
        import psycopg2
        import psycopg2.extras
        USE_POSTGRES = True
        # Render / Heroku compatibility fix for postgres:// scheme
        if settings.DATABASE_URL.startswith("postgres://"):
            settings.DATABASE_URL = settings.DATABASE_URL.replace("postgres://", "postgresql://", 1)
        print("[MEMORY] Using Cloud PostgreSQL Database for Cross-Device Sync")
    except ImportError:
        print("[MEMORY] PostgreSQL URL set but psycopg2-binary not installed. Falling back to local SQLite.")

DATA_DIR = settings.BASE_DIR / "data"
DATA_DIR.mkdir(parents=True, exist_ok=True)
MEMORY_DB = DATA_DIR / "memory.db"

class DBConnection:
    def __init__(self):
        self.is_postgres = USE_POSTGRES

    def get_conn(self):
        if self.is_postgres:
            return psycopg2.connect(settings.DATABASE_URL)
        else:
            conn = sqlite3.connect(MEMORY_DB)
            conn.row_factory = sqlite3.Row
            return conn

    def execute(self, query: str, params: tuple = ()):
        conn = self.get_conn()
        try:
            if self.is_postgres:
                # Convert ? to %s for postgres
                pg_query = query.replace("?", "%s")
                with conn.cursor(cursor_factory=psycopg2.extras.DictCursor) as cur:
                    cur.execute(pg_query, params)
                    conn.commit()
            else:
                conn.execute(query, params)
                conn.commit()
        finally:
            conn.close()

    def fetchall(self, query: str, params: tuple = ()) -> List[Dict[str, Any]]:
        conn = self.get_conn()
        try:
            if self.is_postgres:
                pg_query = query.replace("?", "%s")
                with conn.cursor(cursor_factory=psycopg2.extras.DictCursor) as cur:
                    cur.execute(pg_query, params)
                    rows = cur.fetchall()
                    return [dict(row) for row in rows]
            else:
                cur = conn.execute(query, params)
                rows = cur.fetchall()
                return [dict(row) for row in rows]
        finally:
            conn.close()

    def fetchone(self, query: str, params: tuple = ()) -> Dict[str, Any] | None:
        rows = self.fetchall(query, params)
        return rows[0] if rows else None

db = DBConnection()

def _init_db():
    if USE_POSTGRES:
        conn = db.get_conn()
        try:
            with conn.cursor() as cur:
                cur.execute("""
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
                    CREATE TABLE IF NOT EXISTS tasks (
                        id TEXT PRIMARY KEY,
                        description TEXT,
                        status TEXT,
                        result TEXT,
                        created_at TEXT
                    );
                """)
                conn.commit()
        finally:
            conn.close()
    else:
        conn = sqlite3.connect(MEMORY_DB)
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
            CREATE TABLE IF NOT EXISTS tasks (
                id TEXT PRIMARY KEY,
                description TEXT,
                status TEXT,
                result TEXT,
                created_at TEXT
            );
        """)
        conn.commit()
        conn.close()

_init_db()

# ── Simple keyword similarity ──────────────────────────────────────────────────
def _tokenize(text: str) -> set:
    return set(re.findall(r'\b\w+\b', text.lower()))

def _similarity(a: str, b: str) -> float:
    ta, tb = _tokenize(a), _tokenize(b)
    if not ta or not tb:
        return 0.0
    intersection = len(ta & tb)
    union = len(ta | tb)
    return intersection / union

# ── Conversation memory ────────────────────────────────────────────────────────
def save_conversation(user_msg: str, ai_msg: str):
    ts = datetime.now().isoformat()
    doc_id = hashlib.md5(f"{ts}{user_msg}".encode()).hexdigest()
    combined = f"User: {user_msg}\nSpidey: {ai_msg}"
    
    if USE_POSTGRES:
        query = "INSERT INTO conversations (id, user_msg, ai_msg, combined, created_at) VALUES (?,?,?,?,?) ON CONFLICT (id) DO NOTHING"
    else:
        query = "INSERT OR IGNORE INTO conversations (id, user_msg, ai_msg, combined, created_at) VALUES (?,?,?,?,?)"
    
    db.execute(query, (doc_id, user_msg, ai_msg, combined, ts))

def recall_relevant(query: str, n: int = 3) -> str:
    rows = db.fetchall("SELECT combined, created_at FROM conversations ORDER BY created_at DESC LIMIT 50")
    if not rows:
        return ""
    scored = sorted(rows, key=lambda r: _similarity(query, r["combined"]), reverse=True)
    top = scored[:n]
    return "\n---\n".join([f"[{r['created_at'][:10]}] {r['combined']}" for r in top])

# ── Facts ──────────────────────────────────────────────────────────────────────
def save_fact(fact: str, category: str = "general") -> str:
    ts = datetime.now().isoformat()
    fact_id = hashlib.md5(f"{ts}{fact}".encode()).hexdigest()
    
    if USE_POSTGRES:
        query = "INSERT INTO facts (id, fact, category, created_at) VALUES (?,?,?,?) ON CONFLICT (id) DO NOTHING"
    else:
        query = "INSERT OR IGNORE INTO facts (id, fact, category, created_at) VALUES (?,?,?,?)"
        
    db.execute(query, (fact_id, fact, category, ts))
    return fact_id

def recall_facts(query: str = None, n: int = 5) -> List[Dict]:
    rows = db.fetchall("SELECT fact, category, created_at FROM facts ORDER BY created_at DESC")
    if not rows:
        return []
    if query:
        scored = sorted(rows, key=lambda r: _similarity(query, r["fact"]), reverse=True)
        rows = scored[:n]
    else:
        rows = rows[:n]
    return [{"fact": r["fact"], "category": r["category"], "timestamp": r["created_at"][:10]} for r in rows]

def get_all_facts() -> List[Dict]:
    rows = db.fetchall("SELECT fact, category, created_at FROM facts ORDER BY created_at DESC")
    return [{"fact": r["fact"], "category": r["category"], "timestamp": r["created_at"][:10]} for r in rows]

# ── Profile ────────────────────────────────────────────────────────────────────
def set_profile(key: str, value: str):
    ts = datetime.now().isoformat()
    if USE_POSTGRES:
        query = "INSERT INTO profile (key, value, updated_at) VALUES (?,?,?) ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value, updated_at = EXCLUDED.updated_at"
    else:
        query = "INSERT OR REPLACE INTO profile (key, value, updated_at) VALUES (?,?,?)"
    db.execute(query, (key, value, ts))

def get_profile(key: str, default: str = "") -> str:
    row = db.fetchone("SELECT value FROM profile WHERE key=?", (key,))
    return row["value"] if row else default

def get_full_profile() -> Dict:
    rows = db.fetchall("SELECT key, value, updated_at FROM profile")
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

# ── Tasks ──────────────────────────────────────────────────────────────────────
def save_task(task_id: str, description: str, status: str = "queued", result: str = "") -> str:
    ts = datetime.now().isoformat()
    if USE_POSTGRES:
        query = "INSERT INTO tasks (id, description, status, result, created_at) VALUES (?,?,?,?,?) ON CONFLICT (id) DO UPDATE SET status = EXCLUDED.status, result = EXCLUDED.result"
    else:
        query = "INSERT OR REPLACE INTO tasks (id, description, status, result, created_at) VALUES (?,?,?,?,?)"
    db.execute(query, (task_id, description, status, result, ts))
    return task_id

def get_all_tasks() -> List[Dict]:
    rows = db.fetchall("SELECT id, description, status, result, created_at FROM tasks ORDER BY created_at DESC")
    return [{"id": r["id"], "description": r["description"], "status": r["status"], "result": r["result"], "created_at": r["created_at"]} for r in rows]

def update_task_status(task_id: str, status: str, result: str = ""):
    query = "UPDATE tasks SET status=?, result=? WHERE id=?"
    db.execute(query, (status, result, task_id))

# ── Stats ──────────────────────────────────────────────────────────────────────
def get_stats() -> Dict:
    convs = db.fetchone("SELECT COUNT(*) as cnt FROM conversations")
    facts = db.fetchone("SELECT COUNT(*) as cnt FROM facts")
    prof = db.fetchone("SELECT COUNT(*) as cnt FROM profile")
    tsks = db.fetchone("SELECT COUNT(*) as cnt FROM tasks")
    return {
        "conversations": convs["cnt"] if convs else 0,
        "facts": facts["cnt"] if facts else 0,
        "profile_keys": prof["cnt"] if prof else 0,
        "tasks": tsks["cnt"] if tsks else 0
    }

