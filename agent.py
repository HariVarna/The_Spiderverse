"""
SPIDEY — Core Agent (google-genai backend)
"""

import uuid
import asyncio
from datetime import datetime
from collections import deque
from typing import AsyncGenerator

from google import genai
from google.genai import types
from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from core.config import settings

agent_router = APIRouter()
client = genai.Client(api_key=settings.GEMINI_API_KEY)

conversation_history: list[dict] = []
MAX_HISTORY = 40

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

class StatusResponse(BaseModel):
    status: str
    agent: str
    owner: str
    queue_depth: int
    history_turns: int
    uptime: str

_start_time = datetime.now()

def _build_contents() -> list:
    contents = []
    for msg in conversation_history:
        role = "user" if msg["role"] == "user" else "model"
        contents.append(types.Content(role=role, parts=[types.Part(text=msg["content"])]))
    return contents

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
        uptime=f"{hours:02d}:{mins:02d}h"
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

    response = client.models.generate_content(
        model=settings.MODEL,
        contents=_build_contents(),
        config=types.GenerateContentConfig(
            system_instruction=settings.SYSTEM_PROMPT,
            max_output_tokens=settings.MAX_TOKENS,
        )
    )
    reply = response.text
    conversation_history.append({"role": "assistant", "content": reply})
    return ChatResponse(id=str(uuid.uuid4()), response=reply, timestamp=datetime.now().isoformat())

async def _stream_response(user_message: str) -> AsyncGenerator[str, None]:
    full_response = []
    try:
        contents = _build_contents()
        response = client.models.generate_content_stream(
            model=settings.MODEL,
            contents=contents,
            config=types.GenerateContentConfig(
                system_instruction=settings.SYSTEM_PROMPT,
                max_output_tokens=settings.MAX_TOKENS,
            )
        )
        for chunk in response:
            if chunk.text:
                full_response.append(chunk.text)
                yield f"data: {chunk.text}\n\n"
                await asyncio.sleep(0)

        conversation_history.append({"role": "assistant", "content": "".join(full_response)})
        yield "data: [DONE]\n\n"

    except Exception as e:
        yield f"data: [ERROR] {str(e)}\n\n"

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
