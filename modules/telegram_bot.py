"""
SPIDEY — Telegram Bot Module (Phase 4)
Talk to Spidey from your Android phones
Only responds to your Telegram user ID — fully private & password authenticated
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

_AUTH_TOKEN = ""

def _login_to_spidey(password: str = None) -> bool:
    """Authenticate with Spidey local server to obtain JWT token."""
    global _AUTH_TOKEN
    web_pass = password or os.getenv("WEB_PASSWORD", "spidey123")
    if not web_pass:
        return True
    try:
        payload = json.dumps({"password": web_pass}).encode()
        req = urllib.request.Request(
            f"{SERVER_URL}/auth/login",
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST"
        )
        with urllib.request.urlopen(req, timeout=10) as r:
            if r.status == 200:
                data = json.loads(r.read())
                _AUTH_TOKEN = data.get("token", "")
                return True
    except Exception as e:
        print(f"[TG] Server login attempt error: {e}")
    return False

def _fetch_spidey(endpoint: str, method: str = "GET", payload: dict = None) -> tuple[int, dict]:
    """Execute authenticated HTTP request to local Spidey API."""
    global _AUTH_TOKEN
    if not _AUTH_TOKEN:
        _login_to_spidey()

    url = f"{SERVER_URL}{endpoint}"
    data_bytes = json.dumps(payload).encode() if payload else None
    
    headers = {"Content-Type": "application/json"}
    if _AUTH_TOKEN:
        headers["Authorization"] = f"Bearer {_AUTH_TOKEN}"

    req = urllib.request.Request(url, data=data_bytes, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            body = json.loads(r.read().decode('utf-8'))
            return r.status, body
    except urllib.error.HTTPError as e:
        if e.code == 401:
            # Token invalid/expired — attempt refresh
            if _login_to_spidey():
                headers["Authorization"] = f"Bearer {_AUTH_TOKEN}"
                req2 = urllib.request.Request(url, data=data_bytes, headers=headers, method=method)
                try:
                    with urllib.request.urlopen(req2, timeout=30) as r2:
                        return r2.status, json.loads(r2.read().decode('utf-8'))
                except Exception as e2:
                    return 401, {"error": str(e2)}
        return e.code, {"error": str(e)}
    except Exception as e:
        return 500, {"error": str(e)}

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
    if len(text) > 4000:
        text = text[:4000] + "..."
    _tg("sendMessage", {
        "chat_id": chat_id,
        "text": text,
        "parse_mode": "Markdown"
    })

def _ask_spidey(message: str) -> str:
    """Send message to Spidey server and get response."""
    status, data = _fetch_spidey("/chat", method="POST", payload={"message": message, "stream": False})
    if status == 200:
        return data.get("response", "No response.")
    elif status == 401:
        return "🔐 *Unauthorized.* Access denied. Please authenticate in Telegram using `/login <your_password>`"
    else:
        return f"[ERROR] Could not reach Spidey (HTTP {status}): {data.get('error', 'Unknown error')}"

def _handle_command(chat_id: int, text: str):
    """Handle special Telegram commands and queries."""
    raw = text.strip()
    cmd = raw.lower()

    if cmd.startswith("/login"):
        parts = raw.split(maxsplit=1)
        if len(parts) < 2:
            _send(chat_id, "🔑 *Usage:* `/login <your_password>`")
            return
        pwd = parts[1].strip()
        if _login_to_spidey(pwd):
            _send(chat_id, "✅ *Authenticated successfully!* Telegram is now authorized to talk to Spidey, boss.")
        else:
            _send(chat_id, "❌ *Authentication failed.* Incorrect passcode.")
        return

    if cmd == "/start":
        _send(chat_id, "🕷 *Spidey online.* What's the mission, boss?")
    elif cmd == "/status":
        status, d = _fetch_spidey("/status")
        if status == 200:
            _send(chat_id, f"🟢 *SPIDEY STATUS*\nModel: `{d['model']}`\nUptime: `{d['uptime']}`\nMemories: `{d['memory']['conversations']}`\nQueue: `{d['queue_depth']}`")
        else:
            _send(chat_id, f"❌ Cannot reach Spidey server (HTTP {status}). Try `/login <password>`.")
    elif cmd == "/memory":
        status, d = _fetch_spidey("/memory/facts")
        if status == 200:
            facts = d.get("facts", [])
            if not facts:
                _send(chat_id, "No facts stored yet. Tell me something about yourself!")
            else:
                lines = "\n".join([f"• [{f['category']}] {f['fact']}" for f in facts[:10]])
                _send(chat_id, f"🧠 *What I remember:*\n{lines}")
        else:
            _send(chat_id, f"Could not load memory (HTTP {status}). Try `/login <password>`.")
    elif cmd == "/clear":
        status, d = _fetch_spidey("/history", method="DELETE")
        if status == 200:
            _send(chat_id, "🗑 Session cleared.")
        else:
            _send(chat_id, f"Could not clear session (HTTP {status}).")
    elif cmd == "/help":
        _send(chat_id, """🕷 *SPIDEY BOT COMMANDS*

/start — wake Spidey up
/login <password> — authenticate Telegram bot
/status — system status
/memory — what Spidey remembers
/clear — clear chat session
/help — this menu

*Just type anything to chat!*
Spidey searches the web, remembers you, and speaks on your laptop when you message from here.""")
    else:
        _send(chat_id, "⏳ thinking...")
        reply = _ask_spidey(raw)
        _send(chat_id, reply)

def _poll_loop():
    """Long polling loop — checks for new Telegram messages."""
    print("[TG] Telegram bot started. Polling for messages...")
    _login_to_spidey()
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

                # Security — only respond to configured User ID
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
