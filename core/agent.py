"""
SPIDEY — Core Agent (Phase 2 — with persistent memory)
"""

import uuid
import asyncio
import re
from datetime import datetime
from collections import deque
from typing import AsyncGenerator

from google import genai
from google.genai import types
from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from core.config import settings
from core.voice import speak
from core.memory import (
    save_conversation, build_memory_context,
    save_fact, recall_facts, get_all_facts,
    set_profile, get_profile, get_full_profile,
    get_stats
)

agent_router = APIRouter()
client = genai.Client(api_key=settings.GEMINI_API_KEY)

conversation_history: list[dict] = []
MAX_HISTORY = 20  # shorter since we have persistent memory now

class Task:
    def __init__(self, task_id: str, description: str):
        self.id = task_id
        self.description = description
        self.status = "queued"
        self.created_at = datetime.now().isoformat()
        self.result: str | None = None

task_queue: deque[Task] = deque()
completed_tasks: list[Task] = []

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
    queue_depth: int
    history_turns: int
    uptime: str
    memory: dict

_start_time = datetime.now()

def _detect_and_store_facts(user_msg: str, ai_reply: str):
    """Auto-detect facts to remember from conversation."""
    remember_patterns = [
        r"remember that (.+)",
        r"note that (.+)",
        r"don't forget (.+)",
        r"keep in mind (.+)",
        r"my name is (.+)",
        r"i prefer (.+)",
        r"i like (.+)",
        r"i hate (.+)",
        r"i always (.+)",
        r"i usually (.+)",
        r"i work (?:at|on|with) (.+)",
    ]
    msg_lower = user_msg.lower()
    for pattern in remember_patterns:
        match = re.search(pattern, msg_lower)
        if match:
            fact = match.group(1).strip().rstrip(".")
            category = "preference" if any(w in pattern for w in ["prefer", "like", "hate"]) else \
                       "identity" if "name" in pattern else "general"
            save_fact(fact, category)
            break

def _build_contents() -> list:
    contents = []
    for msg in conversation_history:
        role = "user" if msg["role"] == "user" else "model"
        contents.append(types.Content(role=role, parts=[types.Part(text=msg["content"])]))
    return contents

def _build_system_prompt(user_message: str) -> str:
    """Build system prompt with injected memory context."""
    memory_ctx = build_memory_context(user_message)
    prompt = settings.SYSTEM_PROMPT
    if memory_ctx:
        prompt += f"\n\n--- MEMORY CONTEXT (use this to personalize responses) ---\n{memory_ctx}\n---"
    return prompt

@agent_router.get("/status", response_model=StatusResponse)
async def get_status():
    uptime = datetime.now() - _start_time
    hours, rem = divmod(int(uptime.total_seconds()), 3600)
    mins = rem // 60
    return StatusResponse(
        status="online",
        agent=settings.AGENT_NAME,
        owner=settings.OWNER_NAME,
        queue_depth=len(task_queue),
        history_turns=len(conversation_history),
        uptime=f"{hours:02d}:{mins:02d}h",
        memory=get_stats()
    )

@agent_router.post("/chat")
async def chat(req: ChatRequest):
    if not settings.GEMINI_API_KEY:
        raise HTTPException(status_code=500, detail="GEMINI_API_KEY not set in .env")

    conversation_history.append({"role": "user", "content": req.message})
    if len(conversation_history) > MAX_HISTORY:
        conversation_history.pop(0)

    if req.stream:
        return StreamingResponse(
            _stream_response(req.message),
            media_type="text/event-stream"
        )

    system = _build_system_prompt(req.message)
    response = client.models.generate_content(
        model=settings.MODEL,
        contents=_build_contents(),
        config=types.GenerateContentConfig(
            system_instruction=system,
            max_output_tokens=settings.MAX_TOKENS,
        )
    )
    reply = response.text
    conversation_history.append({"role": "assistant", "content": reply})
    save_conversation(req.message, reply)
    _detect_and_store_facts(req.message, reply)
    speak(reply)
    return ChatResponse(id=str(uuid.uuid4()), response=reply, timestamp=datetime.now().isoformat())

async def _stream_response(user_message: str) -> AsyncGenerator[str, None]:
    full_response = []
    try:
        system = _build_system_prompt(user_message)
        response = client.models.generate_content_stream(
            model=settings.MODEL,
            contents=_build_contents(),
            config=types.GenerateContentConfig(
                system_instruction=system,
                max_output_tokens=settings.MAX_TOKENS,
            )
        )
        for chunk in response:
            if chunk.text:
                full_response.append(chunk.text)
                yield f"data: {chunk.text}\n\n"
                await asyncio.sleep(0)

        reply = "".join(full_response)
        conversation_history.append({"role": "assistant", "content": reply})
        save_conversation(user_message, reply)
        _detect_and_store_facts(user_message, reply)
        speak(reply)
        yield "data: [DONE]\n\n"

    except Exception as e:
        yield f"data: [ERROR] {str(e)}\n\n"

# ── Memory endpoints ───────────────────────────────────────────────────────────

@agent_router.post("/memory/fact")
async def add_fact(req: FactRequest):
    fact_id = save_fact(req.fact, req.category)
    return {"id": fact_id, "fact": req.fact, "category": req.category}

@agent_router.get("/memory/facts")
async def list_facts():
    return {"facts": get_all_facts()}

@agent_router.post("/memory/profile")
async def update_profile(req: ProfileRequest):
    set_profile(req.key, req.value)
    return {"key": req.key, "value": req.value}

@agent_router.get("/memory/profile")
async def get_profile_data():
    return {"profile": get_full_profile()}

@agent_router.get("/memory/stats")
async def memory_stats():
    return get_stats()

# ── Task endpoints ─────────────────────────────────────────────────────────────

@agent_router.post("/task")
async def create_task(req: TaskRequest):
    task = Task(task_id=str(uuid.uuid4())[:8], description=req.description)
    task_queue.append(task)
    asyncio.create_task(_run_task(task))
    return {"id": task.id, "status": "queued", "description": req.description}

async def _run_task(task: Task):
    task.status = "running"
    try:
        response = client.models.generate_content(
            model=settings.MODEL,
            contents=[types.Content(role="user", parts=[types.Part(text=f"[BACKGROUND TASK] {task.description}")])],
            config=types.GenerateContentConfig(system_instruction=settings.SYSTEM_PROMPT)
        )
        task.result = response.text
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
    return {"status": "history cleared"}
