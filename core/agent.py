"""
SPIDEY — Core Agent v5
Groq | Memory | Voice | Web Search | Files | Apps | Notion
"""

import uuid
import asyncio
import re
import json
from datetime import datetime
from collections import deque
from typing import AsyncGenerator

import httpx
from fastapi import APIRouter, HTTPException, Depends, Request
from fastapi.responses import StreamingResponse, Response
from pydantic import BaseModel

from core.config import settings
from core.auth import (
    require_auth,
    verify_password,
    create_access_token,
    revoke_token,
    extract_bearer_token,
    check_login_rate_limit,
    record_failed_login,
    clear_failed_logins,
)
from core.voice import speak
from core.memory import (
    save_conversation, build_memory_context,
    save_fact, get_all_facts,
    set_profile, get_full_profile, get_stats,
    save_task, get_all_tasks as db_get_all_tasks, update_task_status
)
from modules.search import search_web, should_search
from modules.files import search_files, open_file, list_folder, read_file
from modules.apps import open_app, open_url, set_volume, get_available_apps
from modules.notion_api import search_notion, list_databases

agent_router = APIRouter()
GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"

conversation_history = []
MAX_HISTORY = 12
task_queue = deque()
completed_tasks = []
_start_time = datetime.now()
wake_last_trigger = None
_screen_consent_active = False

class ChatRequest(BaseModel):
    message: str
    stream: bool = True

class ChatResponse(BaseModel):
    id: str
    response: str
    timestamp: str

class TaskRequest(BaseModel):
    description: str

class FactRequest(BaseModel):
    fact: str
    category: str = "general"

class ProfileRequest(BaseModel):
    key: str
    value: str

class WakeTrigger(BaseModel):
    triggered: bool
    heard: str = ""

class StatusResponse(BaseModel):
    status: str
    agent: str
    owner: str
    model: str
    queue_depth: int
    history_turns: int
    uptime: str
    memory: dict
    wake_listening: bool
    requires_auth: bool = bool(settings.WEB_PASSWORD)

class LoginRequest(BaseModel):
    password: str

class LoginResponse(BaseModel):
    token: str
    status: str
    owner: str

class Task:
    def __init__(self, tid, desc):
        self.id = tid
        self.description = desc
        self.status = "queued"
        self.created_at = datetime.now().isoformat()
        self.result = None

def _headers():
    return {"Authorization": f"Bearer {settings.GROQ_API_KEY}", "Content-Type": "application/json"}

def _detect_facts(msg):
    patterns = [
        (r"remember that (.+)", "general"),
        (r"my name is (.+)", "identity"),
        (r"i prefer (.+)", "preference"),
        (r"i like (.+)", "preference"),
        (r"i hate (.+)", "preference"),
        (r"i work (?:at|on|with) (.+)", "work"),
        (r"i(?:'m| am) from (.+)", "location"),
        (r"i live in (.+)", "location"),
    ]
    for pattern, category in patterns:
        match = re.search(pattern, msg.lower())
        if match:
            save_fact(match.group(1).strip().rstrip("."), category)
            break

def _detect_action(msg: str) -> str | None:
    """Detect if message is a direct action command."""
    msg_lower = msg.lower().strip()
    from modules.apps import (play_pause, next_track, prev_track,
                               stop_music, get_now_playing, play_song,
                               set_volume, open_app, BROWSER_APPS)

    # Music control
    if any(x in msg_lower for x in ["pause music", "pause song", "pause spotify", "stop music", "stop song"]):
        return play_pause()
    if any(x in msg_lower for x in ["next song", "next track", "skip song", "skip track"]):
        return next_track()
    if any(x in msg_lower for x in ["previous song", "prev song", "last song", "go back"]):
        return prev_track()
    if any(x in msg_lower for x in ["what's playing", "now playing", "current song", "what song"]):
        return get_now_playing()

    # Play specific song
    play_match = re.search(r"play (.+?)(?:\s+on spotify|\s+in spotify|$)", msg_lower)
    if play_match and any(x in msg_lower for x in ["play", "song", "music", "spotify"]):
        song = play_match.group(1).strip()
        if song and len(song) > 1:
            return play_song(song)

    # Volume
    vol_match = re.search(r"(?:set|volume|turn).*?(\d+)%?", msg_lower)
    if vol_match and "volume" in msg_lower:
        return set_volume(int(vol_match.group(1)))

    # Open app
    open_match = re.search(r"(?:open|launch|start|go to) (.+)", msg_lower)
    if open_match:
        target = open_match.group(1).strip()
        for key in BROWSER_APPS:
            if key in target:
                return open_app(target)

    # File search
    if any(x in msg_lower for x in ["find file", "search file", "where is my", "find my"]):
        query = re.sub(r"find file|search file|where is my|find my", "", msg_lower).strip()
        from modules.files import search_files
        return search_files(query)

    # List folder
    for folder in ["downloads", "documents", "desktop", "pictures", "music"]:
        if f"list {folder}" in msg_lower or f"show {folder}" in msg_lower or f"what's in {folder}" in msg_lower:
            from modules.files import list_folder
            return list_folder(folder)

    # Screen perception / Computer Vision
    if any(x in msg_lower for x in ["see my screen", "what's on my screen", "what is on my screen", "look at my screen", "read screen", "describe screen"]):
        from modules.vision import analyze_screen
        return analyze_screen("Describe what is currently visible on the screen and key details.")

    # Voice Typing / Automation — requires explicit confirmation (never auto-execute from chat)
    if msg_lower.startswith("type ") or msg_lower.startswith("type out "):
        text_to_type = re.sub(r"^(?:type out|type)\s+", "", msg, flags=re.IGNORECASE).strip()
        if text_to_type:
            return (
                f"[CONFIRMATION REQUIRED] Automated typing is restricted by security policy. "
                f"Use the confirmed automation endpoint (/api/automation/type with confirm=true) to type {len(text_to_type)} characters."
            )

    # Reminders
    if "remind me to" in msg_lower:
        match = re.search(r"remind me to (.+)", msg_lower)
        if match:
            from modules.calendar_reminders import add_reminder
            from datetime import datetime, timedelta
            # Default to 1 hour from now for quick voice reminders if no exact date given
            target_time = (datetime.now() + timedelta(hours=1)).isoformat()
            return add_reminder(match.group(1).strip(), target_time)

    # Notion
    if "notion" in msg_lower and any(x in msg_lower for x in ["find", "search", "show", "list"]):
        query = re.sub(r"notion|find|search|show|list|in|my", "", msg_lower).strip()
        from modules.notion_api import search_notion, list_databases
        return search_notion(query) if query else list_databases()

    return None

def _build_messages(user_msg, search_results=None, action_result=None):
    now = datetime.now().strftime("%A, %d %B %Y — %H:%M")
    memory_ctx = build_memory_context(user_msg)
    system = settings.SYSTEM_PROMPT + f"\n\nCurrent date/time: {now}"
    if memory_ctx:
        system += f"\n\n--- MEMORY ---\n{memory_ctx[:500]}\n---"
    if search_results:
        system += f"\n\n--- WEB SEARCH RESULTS ---\n{search_results}\n---"
    if action_result:
        system += f"\n\n--- ACTION PERFORMED ---\n{action_result}\nTell the user what was done naturally.\n---"
    msgs = [{"role": "system", "content": system}]
    msgs += conversation_history[-MAX_HISTORY:]
    return msgs

async def _do_search(message: str) -> str | None:
    if not should_search(message):
        return None
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(None, search_web, message)

@agent_router.get("/auth/config")
async def auth_config():
    """Public endpoint: reports whether authentication is enabled (always true)."""
    return {"requires_auth": True}

@agent_router.post("/auth/login", response_model=LoginResponse)
async def login(req: LoginRequest, request: Request):
    """Public endpoint: rate-limited password login returning a signed JWT."""
    client_ip = request.client.host if request.client else "unknown"
    check_login_rate_limit(client_ip)
    if not verify_password(req.password):
        record_failed_login(client_ip)
        raise HTTPException(status_code=401, detail="Invalid password")
    clear_failed_logins(client_ip)
    token = create_access_token({"sub": settings.OWNER_NAME})
    return LoginResponse(token=token, status="authenticated", owner=settings.OWNER_NAME)

@agent_router.post("/auth/logout")
async def logout(request: Request, auth_user = Depends(require_auth)):
    """Revoke the current Bearer token."""
    token = extract_bearer_token(request)
    if token:
        revoke_token(token)
    return {"status": "logged_out"}

@agent_router.get("/auth/check")
async def check_auth(auth_user = Depends(require_auth)):
    return {"authenticated": True, "owner": settings.OWNER_NAME}

@agent_router.get("/status", response_model=StatusResponse)
async def get_status(auth_user = Depends(require_auth)):
    uptime = datetime.now() - _start_time
    h, r = divmod(int(uptime.total_seconds()), 3600)
    m = r // 60
    return StatusResponse(
        status="online", agent=settings.AGENT_NAME,
        owner=settings.OWNER_NAME, model=settings.MODEL,
        queue_depth=len(task_queue),
        history_turns=len(conversation_history),
        uptime=f"{h:02d}:{m:02d}h",
        memory=get_stats(), wake_listening=True
    )

@agent_router.post("/chat")
async def chat(req: ChatRequest, auth_user = Depends(require_auth)):
    if not settings.GROQ_API_KEY:
        raise HTTPException(status_code=500, detail="GROQ_API_KEY not set in .env")
    conversation_history.append({"role": "user", "content": req.message})

    # Check for direct actions first
    action_result = _detect_action(req.message)
    search_results = None
    if not action_result:
        search_results = await _do_search(req.message)

    if req.stream:
        return StreamingResponse(
            _stream(req.message, search_results, action_result),
            media_type="text/event-stream"
        )

    async with httpx.AsyncClient(timeout=30) as c:
        r = await c.post(GROQ_URL, headers=_headers(), json={
            "model": settings.MODEL,
            "messages": _build_messages(req.message, search_results, action_result),
            "max_tokens": settings.MAX_TOKENS
        })
    try:
        d = r.json()
    except ValueError:
        raise HTTPException(status_code=r.status_code, detail=r.text or "Invalid response from Groq API")
    if r.status_code != 200 or "error" in d:
        err_msg = d.get("error", {}).get("message") if isinstance(d.get("error"), dict) else d.get("error")
        raise HTTPException(status_code=r.status_code if r.status_code != 200 else 429, detail=err_msg or "Groq API error")
    reply = d["choices"][0]["message"]["content"]
    conversation_history.append({"role": "assistant", "content": reply})
    save_conversation(req.message, reply)
    _detect_facts(req.message)
    speak(reply)
    return ChatResponse(id=str(uuid.uuid4()), response=reply, timestamp=datetime.now().isoformat())

async def _stream(user_msg, search_results=None, action_result=None) -> AsyncGenerator[str, None]:
    full = []
    try:
        if search_results:
            yield "data: 🔍 searching the web...\n\n"
            await asyncio.sleep(0.1)
            yield "data:  \n\n"
        if action_result:
            yield "data: ⚡ executing action...\n\n"
            await asyncio.sleep(0.1)
            yield "data:  \n\n"

        async with httpx.AsyncClient(timeout=60) as c:
            async with c.stream("POST", GROQ_URL, headers=_headers(), json={
                "model": settings.MODEL,
                "messages": _build_messages(user_msg, search_results, action_result),
                "max_tokens": settings.MAX_TOKENS,
                "stream": True
            }) as r:
                if r.status_code != 200:
                    err_body = (await r.aread()).decode("utf-8", errors="ignore")
                    yield f"data: [ERROR] Groq API ({r.status_code}): {err_body[:200]}\n\n"
                    return
                async for line in r.aiter_lines():
                    if not line.startswith("data: "):
                        continue
                    chunk = line[6:]
                    if chunk.strip() == "[DONE]":
                        break
                    try:
                        text = json.loads(chunk)["choices"][0]["delta"].get("content", "")
                        if text:
                            full.append(text)
                            yield f"data: {text}\n\n"
                            await asyncio.sleep(0)
                    except Exception:
                        continue

        reply = "".join(full)
        conversation_history.append({"role": "assistant", "content": reply})
        save_conversation(user_msg, reply)
        _detect_facts(user_msg)
        speak(reply)
        yield "data: [DONE]\n\n"
    except Exception as e:
        yield f"data: [ERROR] {str(e)}\n\n"

# ── Direct action endpoints ────────────────────────────────────────────────────
@agent_router.get("/files/search")
async def api_search_files(q: str, auth_user = Depends(require_auth)):
    return {"results": search_files(q)}

@agent_router.get("/files/list")
async def api_list_folder(folder: str = "downloads", auth_user = Depends(require_auth)):
    return {"contents": list_folder(folder)}

@agent_router.post("/apps/open")
async def api_open_app(body: dict, auth_user = Depends(require_auth)):
    return {"result": open_app(body.get("app", ""))}

@agent_router.get("/apps/list")
async def api_list_apps(auth_user = Depends(require_auth)):
    return {"apps": get_available_apps()}

@agent_router.get("/notion/search")
async def api_notion_search(q: str, auth_user = Depends(require_auth)):
    return {"results": search_notion(q)}

@agent_router.get("/notion/databases")
async def api_notion_databases(auth_user = Depends(require_auth)):
    return {"databases": list_databases()}

# ── Vision & Automation ────────────────────────────────────────────────────────
class VisionConsentRequest(BaseModel):
    active: bool

@agent_router.post("/vision/consent")
async def api_vision_consent(req: VisionConsentRequest, auth_user = Depends(require_auth)):
    """Explicitly start or stop screen-sharing consent."""
    global _screen_consent_active
    _screen_consent_active = bool(req.active)
    return {"screen_consent": _screen_consent_active}

@agent_router.get("/vision/screenshot")
async def api_screenshot_vision(auth_user = Depends(require_auth)):
    if not _screen_consent_active:
        raise HTTPException(status_code=403, detail="Screen presentation is not active. Explicit consent required.")
    from modules.vision import capture_screen_bytes
    return Response(content=capture_screen_bytes(), media_type="image/jpeg")

@agent_router.post("/vision/analyze")
async def api_analyze_vision(
    prompt: str = "Describe what is on screen",
    consent: bool = False,
    auth_user = Depends(require_auth),
):
    if not _screen_consent_active and not consent:
        raise HTTPException(status_code=403, detail="Screen capture consent required.")
    from modules.vision import analyze_screen
    return {"analysis": analyze_screen(prompt)}

@agent_router.post("/automation/type")
async def api_voice_typing(body: dict, auth_user = Depends(require_auth)):
    if not body.get("confirm"):
        raise HTTPException(
            status_code=403,
            detail="Explicit confirmation (confirm=true) required for keyboard automation.",
        )
    from modules.automation import type_text
    return {"result": type_text(body.get("text", ""))}

@agent_router.post("/reminders/add")
async def api_add_reminder(body: dict, auth_user = Depends(require_auth)):
    from modules.calendar_reminders import add_reminder
    return {"result": add_reminder(body.get("title", ""), body.get("time", ""))}

@agent_router.get("/reminders/list")
async def api_list_reminders(auth_user = Depends(require_auth)):
    from modules.calendar_reminders import get_pending_reminders
    return {"reminders": get_pending_reminders()}

# ── Wake word ──────────────────────────────────────────────────────────────────
@agent_router.post("/wake/trigger")
async def wake_trigger(req: WakeTrigger, auth_user = Depends(require_auth)):
    global wake_last_trigger
    wake_last_trigger = datetime.now().isoformat()
    greeting = "Yeah boss, I'm here. What do you need?"
    speak(greeting)
    conversation_history.append({"role": "assistant", "content": greeting})
    return {"status": "triggered", "response": greeting}

@agent_router.get("/wake/status")
async def wake_status(auth_user = Depends(require_auth)):
    return {"listening": True, "last_trigger": wake_last_trigger}

# ── Memory ─────────────────────────────────────────────────────────────────────
@agent_router.post("/memory/fact")
async def add_fact(req: FactRequest, auth_user = Depends(require_auth)):
    return {"id": save_fact(req.fact, req.category), "fact": req.fact}

@agent_router.get("/memory/facts")
async def list_facts(auth_user = Depends(require_auth)):
    return {"facts": get_all_facts()}

@agent_router.post("/memory/profile")
async def update_profile(req: ProfileRequest, auth_user = Depends(require_auth)):
    set_profile(req.key, req.value)
    return {"key": req.key, "value": req.value}

@agent_router.get("/memory/profile")
async def get_profile_route(auth_user = Depends(require_auth)):
    return {"profile": get_full_profile()}

@agent_router.get("/memory/stats")
async def memory_stats(auth_user = Depends(require_auth)):
    return get_stats()

# ── Voice ──────────────────────────────────────────────────────────────────────
@agent_router.post("/voice/mute")
async def mute(auth_user = Depends(require_auth)):
    import core.voice as v; v.VOICE_MUTED = True
    return {"status": "muted"}

@agent_router.post("/voice/unmute")
async def unmute(auth_user = Depends(require_auth)):
    import core.voice as v; v.VOICE_MUTED = False
    return {"status": "unmuted"}

# ── Tasks ──────────────────────────────────────────────────────────────────────
@agent_router.post("/task")
async def create_task(req: TaskRequest, auth_user = Depends(require_auth)):
    task = Task(str(uuid.uuid4())[:8], req.description)
    task_queue.append(task)
    save_task(task.id, task.description, "queued")
    asyncio.create_task(_run_task(task))
    return {"id": task.id, "status": "queued"}

async def _run_task(task):
    task.status = "running"
    update_task_status(task.id, "running")
    try:
        search_results = await _do_search(task.description)
        async with httpx.AsyncClient(timeout=30) as c:
            r = await c.post(GROQ_URL, headers=_headers(), json={
                "model": settings.MODEL,
                "messages": _build_messages(task.description, search_results),
                "max_tokens": settings.MAX_TOKENS
            })
        d = r.json()
        if r.status_code != 200 or "error" in d:
            err_msg = d.get("error", {}).get("message") if isinstance(d.get("error"), dict) else str(d.get("error", r.text))
            raise RuntimeError(err_msg)
        task.result = d["choices"][0]["message"]["content"]
        task.status = "done"
        update_task_status(task.id, "done", task.result)
    except Exception as e:
        task.result = str(e)
        task.status = "failed"
        update_task_status(task.id, "failed", task.result)
    finally:
        if task in task_queue:
            task_queue.remove(task)
        completed_tasks.append(task)

@agent_router.get("/tasks")
async def get_tasks(auth_user = Depends(require_auth)):
    db_tasks = db_get_all_tasks()
    return {
        "queued": [{"id": t.id, "description": t.description, "status": t.status} for t in task_queue],
        "completed": db_tasks if db_tasks else [{"id": t.id, "description": t.description, "status": t.status, "result": t.result}
                      for t in completed_tasks[-10:]]
    }

@agent_router.delete("/history")
async def clear_history(auth_user = Depends(require_auth)):
    conversation_history.clear()
    return {"status": "cleared"}

# ── Settings ───────────────────────────────────────────────────────────────────
class SettingsUpdateRequest(BaseModel):
    OWNER_NAME: str = None
    GROQ_API_KEY: str = None
    ELEVENLABS_API_KEY: str = None
    TAVILY_API_KEY: str = None
    NOTION_TOKEN: str = None
    TELEGRAM_BOT_TOKEN: str = None
    TELEGRAM_USER_ID: str = None
    WEB_PASSWORD: str = None
    DATABASE_URL: str = None

def _mask_key(key: str) -> str:
    if not key:
        return ""
    if len(key) <= 8:
        return "*" * len(key)
    return key[:4] + "..." + key[-4:]

@agent_router.get("/settings")
async def get_settings(auth_user = Depends(require_auth)):
    return {
        "OWNER_NAME": settings.OWNER_NAME,
        "GROQ_API_KEY": _mask_key(settings.GROQ_API_KEY),
        "ELEVENLABS_API_KEY": _mask_key(settings.ELEVENLABS_API_KEY),
        "TAVILY_API_KEY": _mask_key(settings.TAVILY_API_KEY),
        "NOTION_TOKEN": _mask_key(settings.NOTION_TOKEN),
        "TELEGRAM_BOT_TOKEN": _mask_key(settings.TELEGRAM_BOT_TOKEN),
        "TELEGRAM_USER_ID": str(settings.TELEGRAM_USER_ID),
        "WEB_PASSWORD": "***" if settings.WEB_PASSWORD else "",
        "DATABASE_URL": _mask_key(settings.DATABASE_URL)
    }

@agent_router.post("/settings")
async def update_settings(req: SettingsUpdateRequest, auth_user = Depends(require_auth)):
    updates = {}
    data = req.model_dump(exclude_none=True)
    for k, v in data.items():
        if v is not None and v != "" and not v.startswith("***") and "..." not in v:
            updates[k] = v
        elif k == "OWNER_NAME" and v is not None:
            updates[k] = v

    if updates:
        try:
            settings.update_env_and_settings(updates)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
    return {"status": "success", "updated_keys": list(updates.keys())}

