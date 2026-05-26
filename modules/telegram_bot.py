"""
SPIDEY — Telegram Bot Module (Phase 4)
Talk to Spidey from your Android phones
Only responds to your Telegram user ID — fully private
"""

import os
import json
import time
import threading
import urllib.request
import urllib.error
from dotenv import load_dotenv

load_dotenv()

TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
ALLOWED_ID = int(os.getenv("TELEGRAM_USER_ID", "0"))
BASE_URL = f"https://api.telegram.org/bot{TOKEN}"
SERVER_URL = "http://localhost:8747/api"

def _tg(method: str, data: dict = {}) -> dict:
    """Call Telegram API."""
    try:
        payload = json.dumps(data).encode()
        req = urllib.request.Request(
            f"{BASE_URL}/{method}",
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST"
        )
        with urllib.request.urlopen(req, timeout=10) as r:
            return json.loads(r.read())
    except Exception as e:
        print(f"[TG] API error: {e}")
        return {}

def _send(chat_id: int, text: str):
    """Send message to Telegram."""
    # Split long messages
    if len(text) > 4000:
        text = text[:4000] + "..."
    _tg("sendMessage", {
        "chat_id": chat_id,
        "text": text,
        "parse_mode": "Markdown"
    })

def _ask_spidey(message: str) -> str:
    """Send message to Spidey server and get response."""
    try:
        payload = json.dumps({"message": message, "stream": False}).encode()
        req = urllib.request.Request(
            f"{SERVER_URL}/chat",
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST"
        )
        with urllib.request.urlopen(req, timeout=30) as r:
            data = json.loads(r.read())
            return data.get("response", "No response.")
    except Exception as e:
        return f"[ERROR] Could not reach Spidey: {e}"

def _handle_command(chat_id: int, text: str):
    """Handle special Telegram commands."""
    cmd = text.lower().strip()
    if cmd == "/start":
        _send(chat_id, "🕷 *Spidey online.* What's the mission, boss?")
    elif cmd == "/status":
        try:
            req = urllib.request.Request(f"{SERVER_URL}/status")
            with urllib.request.urlopen(req, timeout=5) as r:
                d = json.loads(r.read())
            _send(chat_id, f"🟢 *SPIDEY STATUS*\nModel: `{d['model']}`\nUptime: `{d['uptime']}`\nMemories: `{d['memory']['conversations']}`\nQueue: `{d['queue_depth']}`")
        except Exception:
            _send(chat_id, "❌ Cannot reach Spidey server.")
    elif cmd == "/memory":
        try:
            req = urllib.request.Request(f"{SERVER_URL}/memory/facts")
            with urllib.request.urlopen(req, timeout=5) as r:
                facts = json.loads(r.read()).get("facts", [])
            if not facts:
                _send(chat_id, "No facts stored yet. Tell me something about yourself!")
            else:
                lines = "\n".join([f"• [{f['category']}] {f['fact']}" for f in facts[:10]])
                _send(chat_id, f"🧠 *What I remember:*\n{lines}")
        except Exception:
            _send(chat_id, "Could not load memory.")
    elif cmd == "/clear":
        try:
            req = urllib.request.Request(f"{SERVER_URL}/history", method="DELETE")
            urllib.request.urlopen(req, timeout=5)
            _send(chat_id, "🗑 Session cleared.")
        except Exception:
            _send(chat_id, "Could not clear session.")
    elif cmd == "/help":
        _send(chat_id, """🕷 *SPIDEY BOT COMMANDS*

/start — wake Spidey up
/status — system status
/memory — what Spidey remembers
/clear — clear chat session
/help — this menu

*Just type anything to chat!*
Spidey searches the web, remembers you, and speaks on your laptop when you message from here.""")
    else:
        # Regular message — ask Spidey
        _send(chat_id, "⏳ thinking...")
        reply = _ask_spidey(text)
        _send(chat_id, reply)

def _poll_loop():
    """Long polling loop — checks for new Telegram messages."""
    print("[TG] Telegram bot started. Polling for messages...")
    offset = 0
    while True:
        try:
            req = urllib.request.Request(
                f"{BASE_URL}/getUpdates?offset={offset}&timeout=30&limit=10"
            )
            with urllib.request.urlopen(req, timeout=35) as r:
                data = json.loads(r.read())

            for update in data.get("result", []):
                offset = update["update_id"] + 1
                msg = update.get("message", {})
                chat_id = msg.get("chat", {}).get("id")
                user_id = msg.get("from", {}).get("id")
                text = msg.get("text", "").strip()

                if not text or not chat_id:
                    continue

                # Security — only respond to your ID
                if ALLOWED_ID and user_id != ALLOWED_ID:
                    _send(chat_id, "🚫 Unauthorized. This is a private bot.")
                    continue

                print(f"[TG] Message from {user_id}: {text}")
                threading.Thread(
                    target=_handle_command,
                    args=(chat_id, text),
                    daemon=True
                ).start()

        except urllib.error.URLError:
            time.sleep(5)
        except Exception as e:
            print(f"[TG] Poll error: {e}")
            time.sleep(3)

def start_telegram_bot():
    """Start Telegram bot in background thread."""
    if not TOKEN:
        print("[TG] TELEGRAM_BOT_TOKEN not set — bot disabled")
        return
    if not ALLOWED_ID:
        print("[TG] TELEGRAM_USER_ID not set — bot disabled")
        return
    t = threading.Thread(target=_poll_loop, daemon=True)
    t.start()
    print(f"[TG] Bot running — only responding to user ID {ALLOWED_ID}")
    return t
