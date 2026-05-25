"""
SPIDEY — Core Agent v3 (Phase 3 — Web Search + Wake Word)
"""

import uuid
import asyncio
import re
import json
from datetime import datetime
from collections import deque
from typing import AsyncGenerator

import httpx
from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from core.config import settings
from core.voice import speak
from core.memory import (
    save_conversation, build_memory_context,
    save_fact, get_all_facts,
    set_profile, get_full_profile, get_stats
)
from modules.search import search_web, should_search

agent_router = APIRouter()
GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"

conversation_history = []
MAX_HISTORY = 12
task_queue = deque()
completed_tasks = []
_start_time = datetime.now()

# Wake word state
wake_listening = False
wake_last_trigger = None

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

def _build_messages(user_msg, search_results=None):
    now = datetime.now().strftime("%A, %d %B %Y — %H:%M")
    memory_ctx = build_memory_context(user_msg)
    system = settings.SYSTEM_PROMPT + f"\n\nCurrent date/time: {now}"
    if memory_ctx:
        system += f"\n\n--- MEMORY ---\n{memory_ctx[:500]}\n---"
    if search_results:
        system += f"\n\n--- WEB SEARCH RESULTS (use these to answer) ---\n{search_results}\n---"
    msgs = [{"role": "system", "content": system}]
    msgs += conversation_history[-MAX_HISTORY:]
    return msgs

async def _do_search(message: str) -> str | None:
    """Run web search if needed."""
    if not should_search(message):
        return None
    loop = asyncio.get_event_loop()
    results = await loop.run_in_executor(None, search_web, message)
    return results

@agent_router.get("/status", response_model=StatusResponse)
async def get_status():
    uptime = datetime.now() - _start_time
    h, r = divmod(int(uptime.total_seconds()), 3600)
    m = r // 60
    return StatusResponse(
        status="online", agent=settings.AGENT_NAME,
        owner=settings.OWNER_NAME, model=settings.MODEL,
        queue_depth=len(task_queue),
        history_turns=len(conversation_history),
        uptime=f"{h:02d}:{m:02d}h",
        memory=get_stats(),
        wake_listening=wake_listening
    )

@agent_router.post("/chat")
async def chat(req: ChatRequest):
    if not settings.GROQ_API_KEY:
        raise HTTPException(status_code=500, detail="GROQ_API_KEY not set in .env")
    conversation_history.append({"role": "user", "content": req.message})
    search_results = await _do_search(req.message)
    if req.stream:
        return StreamingResponse(
            _stream(req.message, search_results),
            media_type="text/event-stream"
        )
    async with httpx.AsyncClient(timeout=30) as c:
        r = await c.post(GROQ_URL, headers=_headers(), json={
            "model": settings.MODEL,
            "messages": _build_messages(req.message, search_results),
            "max_tokens": settings.MAX_TOKENS
        })
    d = r.json()
    if "error" in d:
        raise HTTPException(status_code=429, detail=d["error"]["message"])
    reply = d["choices"][0]["message"]["content"]
    conversation_history.append({"role": "assistant", "content": reply})
    save_conversation(req.message, reply)
    _detect_facts(req.message)
    speak(reply)
    return ChatResponse(id=str(uuid.uuid4()), response=reply, timestamp=datetime.now().isoformat())

async def _stream(user_msg, search_results=None) -> AsyncGenerator[str, None]:
    full = []
    try:
        # Signal search is happening
        if search_results:
            yield "data: 🔍 searching the web...\n\n"
            await asyncio.sleep(0.1)
            yield "data: \n\n"

        async with httpx.AsyncClient(timeout=60) as c:
            async with c.stream("POST", GROQ_URL, headers=_headers(), json={
                "model": settings.MODEL,
                "messages": _build_messages(user_msg, search_results),
                "max_tokens": settings.MAX_TOKENS,
                "stream": True
            }) as r:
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

# ── Wake word endpoint ─────────────────────────────────────────────────────────
@agent_router.post("/wake/trigger")
async def wake_trigger(req: WakeTrigger):
    global wake_last_trigger
    wake_last_trigger = datetime.now().isoformat()
    # Auto-send a greeting when wake word fires
    greeting = "Yeah boss, I'm here. What do you need?"
    speak(greeting)
    conversation_history.append({"role": "assistant", "content": greeting})
    return {"status": "triggered", "response": greeting}

@agent_router.get("/wake/status")
async def wake_status():
    return {"listening": wake_listening, "last_trigger": wake_last_trigger}

# ── Memory endpoints ───────────────────────────────────────────────────────────
@agent_router.post("/memory/fact")
async def add_fact(req: FactRequest):
    return {"id": save_fact(req.fact, req.category), "fact": req.fact}

@agent_router.get("/memory/facts")
async def list_facts():
    return {"facts": get_all_facts()}

@agent_router.post("/memory/profile")
async def update_profile(req: ProfileRequest):
    set_profile(req.key, req.value)
    return {"key": req.key, "value": req.value}

@agent_router.get("/memory/profile")
async def get_profile_route():
    return {"profile": get_full_profile()}

@agent_router.get("/memory/stats")
async def memory_stats():
    return get_stats()

# ── Voice control ──────────────────────────────────────────────────────────────
@agent_router.post("/voice/mute")
async def mute():
    import core.voice as v; v.VOICE_MUTED = True
    return {"status": "muted"}

@agent_router.post("/voice/unmute")
async def unmute():
    import core.voice as v; v.VOICE_MUTED = False
    return {"status": "unmuted"}

# ── Tasks ──────────────────────────────────────────────────────────────────────
@agent_router.post("/task")
async def create_task(req: TaskRequest):
    task = Task(str(uuid.uuid4())[:8], req.description)
    task_queue.append(task)
    asyncio.create_task(_run_task(task))
    return {"id": task.id, "status": "queued"}

async def _run_task(task):
    task.status = "running"
    try:
        search_results = await _do_search(task.description)
        async with httpx.AsyncClient(timeout=30) as c:
            r = await c.post(GROQ_URL, headers=_headers(), json={
                "model": settings.MODEL,
                "messages": _build_messages(task.description, search_results),
                "max_tokens": settings.MAX_TOKENS
            })
        task.result = r.json()["choices"][0]["message"]["content"]
        task.status = "done"
    except Exception as e:
        task.result = str(e)
        task.status = "failed"
    finally:
        if task in task_queue:
            task_queue.remove(task)
        completed_tasks.append(task)

@agent_router.get("/tasks")
async def get_tasks():
    return {
        "queued": [{"id": t.id, "description": t.description, "status": t.status} for t in task_queue],
        "completed": [{"id": t.id, "description": t.description, "status": t.status, "result": t.result}
                      for t in completed_tasks[-10:]]
    }

@agent_router.delete("/history")
async def clear_history():
    conversation_history.clear()
    return {"status": "cleared"}
