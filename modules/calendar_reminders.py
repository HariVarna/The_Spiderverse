"""
SPIDEY — Calendar & Smart Reminders Module
Schedules reminders, tracks calendar appointments, and triggers spoken/Telegram notifications.
"""

import time
import threading
import uuid
from datetime import datetime
from typing import List, Dict
from core.logging_config import logger
from core.memory import db, USE_POSTGRES
from core.voice import speak

def _init_reminders_table():
    if USE_POSTGRES:
        query = """
            CREATE TABLE IF NOT EXISTS reminders (
                id TEXT PRIMARY KEY,
                title TEXT,
                remind_at TEXT,
                category TEXT,
                status TEXT,
                created_at TEXT
            );
        """
    else:
        query = """
            CREATE TABLE IF NOT EXISTS reminders (
                id TEXT PRIMARY KEY,
                title TEXT,
                remind_at TEXT,
                category TEXT,
                status TEXT,
                created_at TEXT
            );
        """
    db.execute(query)

_init_reminders_table()

def add_reminder(title: str, remind_at_iso: str, category: str = "general") -> str:
    """Schedule a reminder at specified ISO datetime string (e.g. 2026-08-12T16:00:00)."""
    rid = str(uuid.uuid4())[:8]
    now = datetime.now().isoformat()
    query = "INSERT INTO reminders (id, title, remind_at, category, status, created_at) VALUES (?,?,?,?,?,?)"
    db.execute(query, (rid, title, remind_at_iso, category, "pending", now))
    return f"Reminder set: '{title}' for {remind_at_iso} [ID: {rid}]"

def get_pending_reminders() -> List[Dict]:
    """Retrieve all pending reminders."""
    rows = db.fetchall("SELECT id, title, remind_at, category FROM reminders WHERE status='pending' ORDER BY remind_at ASC")
    return [{"id": r["id"], "title": r["title"], "remind_at": r["remind_at"], "category": r["category"]} for r in rows]

def check_and_trigger_reminders():
    """Check for due reminders and trigger alert."""
    now_iso = datetime.now().isoformat()
    rows = db.fetchall("SELECT id, title, remind_at FROM reminders WHERE status='pending' AND remind_at <= ?", (now_iso,))
    for r in rows:
        msg = f"Boss, reminder alert: {r['title']}!"
        speak(msg)
        # Notify via Telegram if configured
        try:
            from modules.telegram_bot import _send, ALLOWED_ID
            if ALLOWED_ID:
                _send(ALLOWED_ID, f"⏰ **SPIDEY REMINDER:** {r['title']}")
        except Exception:
            pass
        db.execute("UPDATE reminders SET status='triggered' WHERE id=?", (r["id"],))

def _reminder_loop():
    while True:
        try:
            check_and_trigger_reminders()
        except Exception as e:
            logger.warning("Reminder loop error: %s", e)
        time.sleep(15)

def start_reminder_scheduler():
    t = threading.Thread(target=_reminder_loop, daemon=True)
    t.start()
    return t
