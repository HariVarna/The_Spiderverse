"""
ARACHNOS — Memory Engine V2
Supports local SQLite (WAL mode) and Cloud PostgreSQL / Supabase.
Includes versioned schema migrations, structured categories, weighted relevance scoring,
duplicate detection, CRUD APIs, summarization, and retention policies.
"""

import hashlib
import math
import re
import sqlite3
import uuid
from datetime import datetime, timedelta
from typing import Any, Callable, Dict, List, Optional

from core.config import settings

# ── Structured Memory Categories ───────────────────────────────────────────────
MEMORY_CATEGORIES = (
    "identity",
    "preference",
    "fact",
    "project",
    "goal",
    "technical",
    "episodic",
    "session",
    "general",
)

_STOPWORDS = frozenset({
    "a", "an", "the", "is", "are", "was", "were", "be", "been", "being",
    "in", "on", "at", "to", "for", "of", "and", "or", "but", "if", "so",
    "it", "this", "that", "i", "you", "he", "she", "we", "they", "me", "my",
    "your", "do", "does", "did", "have", "has", "had", "will", "would", "can",
    "could", "what", "when", "where", "who", "how", "with", "from", "by", "as",
})

# Optional pluggable semantic scorer: (query, candidate_text) -> float in [0, 1]
_SEMANTIC_SCORER: Optional[Callable[[str, str], float]] = None


def set_semantic_scorer(scorer: Optional[Callable[[str, str], float]]) -> None:
    """Register an optional local/external semantic similarity scorer."""
    global _SEMANTIC_SCORER
    _SEMANTIC_SCORER = scorer


# ── Database Driver Detection ──────────────────────────────────────────────────
USE_POSTGRES = False
psycopg2 = None

if settings.DATABASE_URL and (
    settings.DATABASE_URL.startswith("postgres://")
    or settings.DATABASE_URL.startswith("postgresql://")
):
    try:
        import psycopg2
        import psycopg2.extras

        USE_POSTGRES = True
        if settings.DATABASE_URL.startswith("postgres://"):
            settings.DATABASE_URL = settings.DATABASE_URL.replace("postgres://", "postgresql://", 1)
        print("[MEMORY] Using Cloud PostgreSQL Database for Cross-Device Sync")
    except ImportError:
        print("[MEMORY] PostgreSQL URL set but psycopg2-binary not installed. Falling back to local SQLite.")

DATA_DIR = settings.BASE_DIR / "data"
DATA_DIR.mkdir(parents=True, exist_ok=True)
MEMORY_DB = DATA_DIR / "memory.db"


class DBConnection:
    def __init__(self, db_path=None):
        self.is_postgres = USE_POSTGRES
        self.db_path = db_path or MEMORY_DB

    def get_conn(self):
        if self.is_postgres:
            return psycopg2.connect(settings.DATABASE_URL)
        conn = sqlite3.connect(self.db_path, timeout=5.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA busy_timeout=5000;")
        return conn

    def execute(self, query: str, params: tuple = ()):
        conn = self.get_conn()
        try:
            if self.is_postgres:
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
            cur = conn.execute(query, params)
            rows = cur.fetchall()
            return [dict(row) for row in rows]
        finally:
            conn.close()

    def fetchone(self, query: str, params: tuple = ()) -> Optional[Dict[str, Any]]:
        rows = self.fetchall(query, params)
        return rows[0] if rows else None


db = DBConnection()


# ── Versioned Schema Migrations ────────────────────────────────────────────────
def _safe_add_column(conn, table: str, column: str, col_def: str) -> None:
    if USE_POSTGRES:
        with conn.cursor() as cur:
            cur.execute(f"ALTER TABLE {table} ADD COLUMN IF NOT EXISTS {column} {col_def};")
        return
    cols = {row[1] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()}
    if column not in cols:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {col_def};")


def run_migrations(connection_mgr: DBConnection = db) -> int:
    """Apply idempotent schema migrations and return current schema version."""
    conn = connection_mgr.get_conn()
    try:
        if connection_mgr.is_postgres:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    CREATE TABLE IF NOT EXISTS schema_migrations (
                        version INTEGER PRIMARY KEY,
                        applied_at TEXT
                    );
                    """
                )
                conn.commit()
        else:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS schema_migrations (
                    version INTEGER PRIMARY KEY,
                    applied_at TEXT
                );
                """
            )
            conn.commit()

        applied_rows = connection_mgr.fetchall("SELECT version FROM schema_migrations")
        applied = {r["version"] for r in applied_rows}
        now = datetime.now().isoformat()

        # Migration 1: Base tables
        if 1 not in applied:
            stmts = [
                """CREATE TABLE IF NOT EXISTS conversations (
                    id TEXT PRIMARY KEY, user_msg TEXT, ai_msg TEXT, combined TEXT, created_at TEXT
                )""",
                """CREATE TABLE IF NOT EXISTS facts (
                    id TEXT PRIMARY KEY, fact TEXT, category TEXT, created_at TEXT
                )""",
                """CREATE TABLE IF NOT EXISTS profile (
                    key TEXT PRIMARY KEY, value TEXT, updated_at TEXT
                )""",
                """CREATE TABLE IF NOT EXISTS tasks (
                    id TEXT PRIMARY KEY, description TEXT, status TEXT, result TEXT, created_at TEXT
                )""",
            ]
            for s in stmts:
                connection_mgr.execute(s)
            connection_mgr.execute(
                "INSERT INTO schema_migrations (version, applied_at) VALUES (?,?)", (1, now)
            )

        # Migration 2: Sessions, session_id on conversations, importance/hash on facts
        if 2 not in applied:
            connection_mgr.execute(
                """CREATE TABLE IF NOT EXISTS sessions (
                    id TEXT PRIMARY KEY,
                    title TEXT,
                    owner TEXT,
                    summary TEXT,
                    created_at TEXT,
                    updated_at TEXT
                )"""
            )
            c2 = connection_mgr.get_conn()
            try:
                _safe_add_column(c2, "conversations", "session_id", "TEXT DEFAULT 'default'")
                _safe_add_column(c2, "facts", "importance", "INTEGER DEFAULT 5")
                _safe_add_column(c2, "facts", "updated_at", "TEXT")
                _safe_add_column(c2, "facts", "normalized_hash", "TEXT")
                c2.commit()
            finally:
                c2.close()
            connection_mgr.execute(
                "INSERT INTO schema_migrations (version, applied_at) VALUES (?,?)", (2, now)
            )

        rows = connection_mgr.fetchall("SELECT MAX(version) as v FROM schema_migrations")
        return int(rows[0]["v"] or 0) if rows else 0
    finally:
        conn.close()


run_migrations(db)


# ── Relevance & Similarity Scoring ─────────────────────────────────────────────
def _tokenize(text: str) -> List[str]:
    return [t for t in re.findall(r"\b\w+\b", text.lower()) if t not in _STOPWORDS and len(t) > 1]


def _normalize_text(text: str) -> str:
    return re.sub(r"\s+", " ", text.strip().lower())


def _hash_normalized(text: str) -> str:
    return hashlib.sha256(_normalize_text(text).encode("utf-8")).hexdigest()[:32]


def _keyword_score(query: str, document: str, idf: Optional[Dict[str, float]] = None) -> float:
    q_tokens = set(_tokenize(query))
    d_tokens = set(_tokenize(document))
    if not q_tokens or not d_tokens:
        return 0.0
    overlap = q_tokens & d_tokens
    if not overlap:
        return 0.0
    if idf:
        num = sum(idf.get(t, 1.0) for t in overlap)
        den = sum(idf.get(t, 1.0) for t in q_tokens) or 1.0
        return num / den
    return len(overlap) / len(q_tokens | d_tokens)


def _recency_boost(iso_ts: str) -> float:
    try:
        dt = datetime.fromisoformat(iso_ts)
        age_days = max(0.0, (datetime.now() - dt).total_seconds() / 86400.0)
        return 1.0 / (1.0 + 0.1 * age_days)
    except Exception:
        return 0.5


def _score_candidate(query: str, text: str, created_at: str, importance: int = 5, idf: Optional[Dict[str, float]] = None) -> float:
    kw = _keyword_score(query, text, idf=idf)
    sem = _SEMANTIC_SCORER(query, text) if _SEMANTIC_SCORER else 0.0
    rec = _recency_boost(created_at)
    imp = max(1, min(10, importance or 5)) / 10.0
    if _SEMANTIC_SCORER:
        return (0.45 * kw) + (0.35 * sem) + (0.10 * rec) + (0.10 * imp)
    return (0.65 * kw) + (0.20 * rec) + (0.15 * imp)


def _compute_idf(docs: List[str]) -> Dict[str, float]:
    n = len(docs)
    if n == 0:
        return {}
    df: Dict[str, int] = {}
    for doc in docs:
        for tok in set(_tokenize(doc)):
            df[tok] = df.get(tok, 0) + 1
    return {tok: math.log((n + 1) / (cnt + 1)) + 1.0 for tok, cnt in df.items()}


# ── Conversation Memory ────────────────────────────────────────────────────────
def save_conversation(user_msg: str, ai_msg: str, session_id: str = "default") -> str:
    ts = datetime.now().isoformat()
    doc_id = str(uuid.uuid4())
    combined = f"User: {user_msg}\nSpidey: {ai_msg}"

    if USE_POSTGRES:
        query = (
            "INSERT INTO conversations (id, user_msg, ai_msg, combined, created_at, session_id) "
            "VALUES (?,?,?,?,?,?) ON CONFLICT (id) DO NOTHING"
        )
    else:
        query = (
            "INSERT OR IGNORE INTO conversations (id, user_msg, ai_msg, combined, created_at, session_id) "
            "VALUES (?,?,?,?,?,?)"
        )

    db.execute(query, (doc_id, user_msg, ai_msg, combined, ts, session_id))
    return doc_id


def get_session_conversations(session_id: str = "default", limit: int = 24) -> List[Dict[str, Any]]:
    rows = db.fetchall(
        "SELECT id, user_msg, ai_msg, created_at, session_id FROM conversations "
        "WHERE session_id=? ORDER BY created_at DESC LIMIT ?",
        (session_id, limit),
    )
    rows.reverse()
    return rows


def delete_session_conversations(session_id: str) -> None:
    db.execute("DELETE FROM conversations WHERE session_id=?", (session_id,))


def recall_relevant(query: str, n: int = 3, session_id: Optional[str] = None) -> str:
    if session_id:
        rows = db.fetchall(
            "SELECT combined, created_at FROM conversations WHERE session_id=? ORDER BY created_at DESC LIMIT 200",
            (session_id,),
        )
    else:
        rows = db.fetchall("SELECT combined, created_at FROM conversations ORDER BY created_at DESC LIMIT 200")
    if not rows:
        return ""
    idf = _compute_idf([r["combined"] for r in rows])
    scored = sorted(
        rows,
        key=lambda r: _score_candidate(query, r["combined"], r["created_at"], idf=idf),
        reverse=True,
    )
    top = scored[:n]
    return "\n---\n".join([f"[{r['created_at'][:10]}] {r['combined']}" for r in top])


# ── Facts & Structured Memory CRUD ─────────────────────────────────────────────
def _normalize_category(category: str) -> str:
    c = (category or "general").strip().lower()
    return c if c in MEMORY_CATEGORIES else "general"


def save_fact(fact: str, category: str = "general", importance: int = 5) -> str:
    clean_fact = fact.strip()
    if not clean_fact:
        return ""
    cat = _normalize_category(category)
    imp = max(1, min(10, int(importance)))
    norm_hash = _hash_normalized(clean_fact)
    ts = datetime.now().isoformat()

    # Duplicate detection by normalized hash
    existing = db.fetchone("SELECT id, importance FROM facts WHERE normalized_hash=?", (norm_hash,))
    if existing:
        if imp > (existing.get("importance") or 5):
            db.execute("UPDATE facts SET importance=?, updated_at=?, category=? WHERE id=?", (imp, ts, cat, existing["id"]))
        return existing["id"]

    # Near-duplicate detection within same category
    same_cat = db.fetchall("SELECT id, fact FROM facts WHERE category=?", (cat,))
    for row in same_cat:
        if _keyword_score(clean_fact, row["fact"]) >= 0.85 and _keyword_score(row["fact"], clean_fact) >= 0.85:
            db.execute("UPDATE facts SET fact=?, importance=?, updated_at=?, normalized_hash=? WHERE id=?", (clean_fact, imp, ts, norm_hash, row["id"]))
            return row["id"]

    fact_id = str(uuid.uuid4())[:12]
    if USE_POSTGRES:
        query = (
            "INSERT INTO facts (id, fact, category, created_at, importance, updated_at, normalized_hash) "
            "VALUES (?,?,?,?,?,?,?) ON CONFLICT (id) DO NOTHING"
        )
    else:
        query = (
            "INSERT OR IGNORE INTO facts (id, fact, category, created_at, importance, updated_at, normalized_hash) "
            "VALUES (?,?,?,?,?,?,?)"
        )
    db.execute(query, (fact_id, clean_fact, cat, ts, imp, ts, norm_hash))
    return fact_id


def update_fact(fact_id: str, fact: Optional[str] = None, category: Optional[str] = None, importance: Optional[int] = None) -> bool:
    existing = db.fetchone("SELECT id, fact, category, importance FROM facts WHERE id=?", (fact_id,))
    if not existing:
        return False
    new_fact = fact.strip() if fact is not None else existing["fact"]
    new_cat = _normalize_category(category) if category is not None else existing["category"]
    new_imp = max(1, min(10, int(importance))) if importance is not None else (existing.get("importance") or 5)
    ts = datetime.now().isoformat()
    norm_hash = _hash_normalized(new_fact)
    db.execute(
        "UPDATE facts SET fact=?, category=?, importance=?, updated_at=?, normalized_hash=? WHERE id=?",
        (new_fact, new_cat, new_imp, ts, norm_hash, fact_id),
    )
    return True


def delete_fact(fact_id: str) -> bool:
    existing = db.fetchone("SELECT id FROM facts WHERE id=?", (fact_id,))
    if not existing:
        return False
    db.execute("DELETE FROM facts WHERE id=?", (fact_id,))
    return True


def search_memories(query: str = "", category: Optional[str] = None, limit: int = 20) -> List[Dict[str, Any]]:
    if category:
        rows = db.fetchall(
            "SELECT id, fact, category, created_at, importance FROM facts WHERE category=? ORDER BY created_at DESC",
            (_normalize_category(category),),
        )
    else:
        rows = db.fetchall("SELECT id, fact, category, created_at, importance FROM facts ORDER BY created_at DESC")

    if not rows:
        return []

    if query.strip():
        idf = _compute_idf([r["fact"] for r in rows])
        rows = sorted(
            rows,
            key=lambda r: _score_candidate(query, r["fact"], r["created_at"], r.get("importance") or 5, idf=idf),
            reverse=True,
        )

    return [
        {
            "id": r["id"],
            "fact": r["fact"],
            "category": r["category"],
            "importance": r.get("importance") or 5,
            "timestamp": r["created_at"][:10],
        }
        for r in rows[:limit]
    ]


def recall_facts(query: str = None, n: int = 5) -> List[Dict]:
    return search_memories(query=query or "", limit=n)


def get_all_facts() -> List[Dict]:
    return search_memories(query="", limit=500)


def get_memory_categories() -> Dict[str, int]:
    rows = db.fetchall("SELECT category, COUNT(*) as cnt FROM facts GROUP BY category")
    counts = {cat: 0 for cat in MEMORY_CATEGORIES}
    for r in rows:
        counts[r["category"]] = r["cnt"]
    return counts


# ── Profile ────────────────────────────────────────────────────────────────────
def set_profile(key: str, value: str):
    ts = datetime.now().isoformat()
    if USE_POSTGRES:
        query = (
            "INSERT INTO profile (key, value, updated_at) VALUES (?,?,?) "
            "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value, updated_at = EXCLUDED.updated_at"
        )
    else:
        query = "INSERT OR REPLACE INTO profile (key, value, updated_at) VALUES (?,?,?)"
    db.execute(query, (key, value, ts))


def get_profile(key: str, default: str = "") -> str:
    row = db.fetchone("SELECT value FROM profile WHERE key=?", (key,))
    return row["value"] if row else default


def get_full_profile() -> Dict:
    rows = db.fetchall("SELECT key, value, updated_at FROM profile")
    return {r["key"]: {"value": r["value"], "updated": r["updated_at"][:10]} for r in rows}


# ── Retention & Summarization ──────────────────────────────────────────────────
def apply_retention_policy(max_conversations: int = 1000, max_age_days: int = 90) -> Dict[str, int]:
    """Prune old episodic conversations beyond retention limits; preserve high-importance facts."""
    cutoff = (datetime.now() - timedelta(days=max_age_days)).isoformat()
    before = db.fetchone("SELECT COUNT(*) as cnt FROM conversations")
    before_cnt = before["cnt"] if before else 0
    db.execute("DELETE FROM conversations WHERE created_at < ?", (cutoff,))
    if max_conversations > 0:
        rows = db.fetchall("SELECT id FROM conversations ORDER BY created_at DESC LIMIT 1 OFFSET ?", (max_conversations,))
        if rows:
            oldest_keep = db.fetchone(
                "SELECT created_at FROM conversations ORDER BY created_at DESC LIMIT 1 OFFSET ?",
                (max_conversations - 1,),
            )
            if oldest_keep:
                db.execute("DELETE FROM conversations WHERE created_at < ?", (oldest_keep["created_at"],))
    after = db.fetchone("SELECT COUNT(*) as cnt FROM conversations")
    after_cnt = after["cnt"] if after else 0
    return {"deleted_conversations": max(0, before_cnt - after_cnt), "remaining_conversations": after_cnt}


# ── Context Builder ────────────────────────────────────────────────────────────
def build_memory_context(user_message: str, session_id: Optional[str] = None, max_chars: int = 1800) -> str:
    parts = []
    relevant = recall_relevant(user_message, n=3, session_id=session_id)
    if relevant:
        parts.append(f"[RELEVANT PAST CONVERSATIONS]\n{relevant}")
    facts = recall_facts(user_message, n=5)
    if facts:
        lines = "\n".join([f"- [{f['category']}] {f['fact']}" for f in facts])
        parts.append(f"[KNOWN FACTS ABOUT OWNER]\n{lines}")
    profile = get_full_profile()
    if profile:
        lines = "\n".join([f"- {k}: {v['value']}" for k, v in profile.items()])
        parts.append(f"[OWNER PROFILE]\n{lines}")
    combined = "\n\n".join(parts)
    if len(combined) > max_chars:
        combined = combined[:max_chars].rsplit("\n", 1)[0]
    return combined


# ── Tasks ──────────────────────────────────────────────────────────────────────
def save_task(task_id: str, description: str, status: str = "queued", result: str = "") -> str:
    ts = datetime.now().isoformat()
    if USE_POSTGRES:
        query = (
            "INSERT INTO tasks (id, description, status, result, created_at) VALUES (?,?,?,?,?) "
            "ON CONFLICT (id) DO UPDATE SET status = EXCLUDED.status, result = EXCLUDED.result"
        )
    else:
        query = "INSERT OR REPLACE INTO tasks (id, description, status, result, created_at) VALUES (?,?,?,?,?)"
    db.execute(query, (task_id, description, status, result, ts))
    return task_id


def get_all_tasks() -> List[Dict]:
    rows = db.fetchall("SELECT id, description, status, result, created_at FROM tasks ORDER BY created_at DESC")
    return [
        {
            "id": r["id"],
            "description": r["description"],
            "status": r["status"],
            "result": r["result"],
            "created_at": r["created_at"],
        }
        for r in rows
    ]


def update_task_status(task_id: str, status: str, result: str = ""):
    query = "UPDATE tasks SET status=?, result=? WHERE id=?"
    db.execute(query, (status, result, task_id))


# ── Stats ──────────────────────────────────────────────────────────────────────
def get_stats() -> Dict:
    convs = db.fetchone("SELECT COUNT(*) as cnt FROM conversations")
    facts = db.fetchone("SELECT COUNT(*) as cnt FROM facts")
    prof = db.fetchone("SELECT COUNT(*) as cnt FROM profile")
    tsks = db.fetchone("SELECT COUNT(*) as cnt FROM tasks")
    sess = db.fetchone("SELECT COUNT(*) as cnt FROM sessions")
    return {
        "conversations": convs["cnt"] if convs else 0,
        "facts": facts["cnt"] if facts else 0,
        "profile_keys": prof["cnt"] if prof else 0,
        "tasks": tsks["cnt"] if tsks else 0,
        "sessions": sess["cnt"] if sess else 0,
    }
