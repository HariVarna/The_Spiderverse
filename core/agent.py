"""
SPIDEY — Core Agent v3
Groq via httpx | Memory | Voice | Web search ready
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

agent_router = APIRouter()
GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"

conversation_history = []
MAX_HISTORY = 12

class Task:
    def __init__(self, tid, desc):
        self.id = tid
        self.description = desc
        self.status = "queued"
        self.created_at = datetime.now().isoformat()
        self.result = None

task_queue = deque()
completed_tasks = []
_start_time = datetime.now()

# ── Pydantic models ────────────────────────────────────────────────────────────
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

class StatusResponse(BaseModel):
    status: str
    agent: str
    owner: str
    model: str
    queue_depth: int
    history_turns: int
    uptime: str
    memory: dict

# ── Helpers ────────────────────────────────────────────────────────────────────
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

def _build_messages(user_msg):
    now = datetime.now().strftime("%A, %d %B %Y — %H:%M")
    memory_ctx = build_memory_context(user_msg)
    system = settings.SYSTEM_PROMPT + f"\n\nCurrent date/time: {now}"
    if memory_ctx:
        system += f"\n\n--- MEMORY CONTEXT ---\n{memory_ctx[:600]}\n---"
    msgs = [{"role": "system", "content": system}]
    msgs += conversation_history[-MAX_HISTORY:]
    return msgs

# ── Status ─────────────────────────────────────────────────────────────────────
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
        uptime=f"{h:02d}:{m:02d}h", memory=get_stats()
    )

# ── Chat ───────────────────────────────────────────────────────────────────────
@agent_router.post("/chat")
async def chat(req: ChatRequest):
    if not settings.GROQ_API_KEY:
        raise HTTPException(status_code=500, detail="GROQ_API_KEY not set in .env")
    conversation_history.append({"role": "user", "content": req.message})
    if req.stream:
        return StreamingResponse(_stream(req.message), media_type="text/event-stream")
    async with httpx.AsyncClient(timeout=30) as c:
        r = await c.post(GROQ_URL, headers=_headers(), json={
            "model": settings.MODEL, "messages": _build_messages(req.message),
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

async def _stream(user_msg) -> AsyncGenerator[str, None]:
    full = []
    try:
        async with httpx.AsyncClient(timeout=60) as c:
            async with c.stream("POST", GROQ_URL, headers=_headers(), json={
                "model": settings.MODEL, "messages": _build_messages(user_msg),
                "max_tokens": settings.MAX_TOKENS, "stream": True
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
        async with httpx.AsyncClient(timeout=30) as c:
            r = await c.post(GROQ_URL, headers=_headers(), json={
                "model": settings.MODEL,
                "messages": [
                    {"role": "system", "content": settings.SYSTEM_PROMPT},
                    {"role": "user", "content": f"[TASK] {task.description}"}
                ],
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
        "completed": [{"id": t.id, "description": t.description, "status": t.status, "result": t.result} for t in completed_tasks[-10:]]
    }

@agent_router.delete("/history")
async def clear_history():
    conversation_history.clear()
    return {"status": "cleared"}
