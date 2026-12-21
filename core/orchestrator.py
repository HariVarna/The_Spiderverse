"""
ARACHNOS — Intelligence Engine V2 Orchestrator
Observable workflow:
User request -> Understand intent -> Plan -> Select tools -> Validate permissions -> Execute -> Verify -> Respond
"""

import asyncio
import json
import platform
import re
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, AsyncGenerator, Dict, List, Optional

from core.config import settings
from core.llm import LLMProviderError, llm_manager
from core.memory import (
    build_memory_context,
    get_all_tasks as db_get_all_tasks,
    save_fact,
    save_task,
    update_task_status,
)
from core.sessions import session_manager
from core.tools import ToolExecutionResult, tool_executor, tool_registry
from core.voice import speak


def detect_and_store_facts(msg: str) -> None:
    """Extract structured facts with category & importance from user message."""
    patterns = [
        (r"remember that (.+)", "fact", 7),
        (r"my name is (.+)", "identity", 9),
        (r"i prefer (.+)", "preference", 7),
        (r"i like (.+)", "preference", 6),
        (r"i hate (.+)", "preference", 7),
        (r"i work (?:at|on|with) (.+)", "project", 7),
        (r"my goal is (.+)", "goal", 8),
        (r"i use (.+) for (.+)", "technical", 6),
        (r"i(?:'m| am) from (.+)", "identity", 8),
        (r"i live in (.+)", "identity", 8),
    ]
    lower = msg.lower()
    for pattern, category, importance in patterns:
        match = re.search(pattern, lower)
        if match:
            save_fact(match.group(1).strip().rstrip("."), category=category, importance=importance)
            break


class ContextManager:
    """Assembles bounded system + memory + session summary + conversation history."""

    @staticmethod
    def build_system_prompt(user_msg: str, session_id: str, owner: str) -> str:
        now = datetime.now().strftime("%A, %d %B %Y — %H:%M")
        os_name = platform.system()
        base = settings.SYSTEM_PROMPT.replace("Spider-Man", settings.OWNER_NAME)
        parts = [f"{base}\n\nRuntime OS: {os_name}\nCurrent date/time: {now}"]

        summary = session_manager.get_summary(session_id, owner=owner)
        if summary:
            parts.append(f"--- SESSION SUMMARY ---\n{summary}")

        memory_ctx = build_memory_context(user_msg, session_id=session_id, max_chars=1800)
        if memory_ctx:
            parts.append(f"--- MEMORY ---\n{memory_ctx}")

        return "\n\n".join(parts)

    @staticmethod
    def build_messages(
        user_msg: str,
        session_id: str = "default",
        owner: str = "owner",
        tool_observations: Optional[List[str]] = None,
    ) -> List[Dict[str, Any]]:
        system_content = ContextManager.build_system_prompt(user_msg, session_id, owner)
        if tool_observations:
            system_content += "\n\n--- TOOL RESULTS ---\n" + "\n".join(tool_observations)
        msgs: List[Dict[str, Any]] = [{"role": "system", "content": system_content}]
        msgs.extend(session_manager.get_history(session_id, owner=owner))
        msgs.append({"role": "user", "content": user_msg})
        return msgs


@dataclass
class AgentTurnResult:
    reply: str
    session_id: str
    actions: List[Dict[str, Any]] = field(default_factory=list)
    model: str = ""
    provider: str = "groq"


class AgentOrchestrator:
    """Coordinates intent understanding, structured tool execution, verification, and response generation."""

    def __init__(self):
        self.context = ContextManager()

    async def _plan_and_execute_tools(
        self,
        user_msg: str,
        session_id: str,
        owner: str,
        confirmed: bool = False,
    ) -> tuple[List[str], List[Dict[str, Any]], Optional[str]]:
        """
        Ask the LLM if structured tool calls are needed.
        Returns (observations, action_summaries, direct_reply_if_no_tools_needed).
        """
        provider = llm_manager.get()
        messages = self.context.build_messages(user_msg, session_id=session_id, owner=owner)
        tools = tool_registry.to_openai_tools()

        resp = await provider.chat(
            messages=messages,
            model=settings.MODEL,
            max_tokens=settings.MAX_TOKENS,
            tools=tools,
            tool_choice="auto",
        )

        if not resp.tool_calls:
            return [], [], resp.content

        observations: List[str] = []
        actions: List[Dict[str, Any]] = []
        for tc in resp.tool_calls[:4]:
            fn = tc.get("function") or {}
            name = fn.get("name", "")
            raw_arg_str = fn.get("arguments", "{}")
            try:
                args = json.loads(raw_arg_str) if isinstance(raw_arg_str, str) else (raw_arg_str or {})
            except json.JSONDecodeError:
                args = {}

            res: ToolExecutionResult = await tool_executor.execute(
                tool_name=name,
                raw_args=args,
                session_id=session_id,
                confirmed=confirmed,
            )
            actions.append({
                "tool": name,
                "status": res.status,
                "requires_confirmation": res.requires_confirmation,
            })
            if res.status == "success":
                observations.append(f"[{name} -> success]\n{res.output[:1200]}")
            elif res.status == "confirmation_required":
                observations.append(f"[{name} -> confirmation_required]\n{res.output}")
            elif res.status == "duplicate_skipped":
                observations.append(f"[{name} -> skipped duplicate]")
            else:
                observations.append(f"[{name} -> {res.status}]\n{res.error or res.output}")

        return observations, actions, None

    async def run_turn(
        self,
        user_msg: str,
        session_id: str = "default",
        owner: str = "owner",
        confirmed: bool = False,
        speak_reply: bool = True,
    ) -> AgentTurnResult:
        observations, actions, direct_reply = await self._plan_and_execute_tools(
            user_msg, session_id=session_id, owner=owner, confirmed=confirmed
        )

        provider = llm_manager.get()
        if direct_reply is not None:
            reply = direct_reply
        else:
            final_msgs = self.context.build_messages(
                user_msg, session_id=session_id, owner=owner, tool_observations=observations
            )
            final_resp = await provider.chat(
                messages=final_msgs,
                model=settings.MODEL,
                max_tokens=settings.MAX_TOKENS,
            )
            reply = final_resp.content

        await session_manager.append_turn(session_id, user_msg, reply, owner=owner)
        detect_and_store_facts(user_msg)
        if speak_reply and reply:
            speak(reply)
        return AgentTurnResult(
            reply=reply,
            session_id=session_id,
            actions=actions,
            model=settings.MODEL,
            provider=provider.name,
        )

    async def stream_turn(
        self,
        user_msg: str,
        session_id: str = "default",
        owner: str = "owner",
        confirmed: bool = False,
    ) -> AsyncGenerator[str, None]:
        full: List[str] = []
        try:
            observations, actions, direct_reply = await self._plan_and_execute_tools(
                user_msg, session_id=session_id, owner=owner, confirmed=confirmed
            )
            for act in actions:
                yield f"data: [{act['tool']}: {act['status']}] \n\n"
                await asyncio.sleep(0)

            if direct_reply is not None:
                full.append(direct_reply)
                yield f"data: {direct_reply}\n\n"
            else:
                provider = llm_manager.get()
                final_msgs = self.context.build_messages(
                    user_msg, session_id=session_id, owner=owner, tool_observations=observations
                )
                async for delta in provider.stream(
                    messages=final_msgs,
                    model=settings.MODEL,
                    max_tokens=settings.MAX_TOKENS,
                ):
                    full.append(delta)
                    yield f"data: {delta}\n\n"
                    await asyncio.sleep(0)

            reply = "".join(full)
            if reply:
                await session_manager.append_turn(session_id, user_msg, reply, owner=owner)
                detect_and_store_facts(user_msg)
                speak(reply)
            yield "data: [DONE]\n\n"
        except LLMProviderError as e:
            yield f"data: [ERROR] {e}\n\n"
        except Exception as e:
            yield f"data: [ERROR] {e}\n\n"


@dataclass
class ManagedTask:
    id: str
    description: str
    session_id: str
    owner: str
    status: str = "queued"
    progress: str = "queued"
    created_at: str = field(default_factory=lambda: datetime.now().isoformat())
    result: Optional[str] = None
    _asyncio_task: Optional[asyncio.Task] = field(default=None, repr=False)


class TaskManager:
    """Tracks multi-step background tasks with progress, cancellation, and DB persistence."""

    def __init__(self):
        self._active: Dict[str, ManagedTask] = {}
        self._completed: List[ManagedTask] = []

    def queue_depth(self) -> int:
        return len(self._active)

    def create(self, description: str, session_id: str = "default", owner: str = "owner") -> ManagedTask:
        tid = str(uuid.uuid4())[:8]
        task = ManagedTask(id=tid, description=description, session_id=session_id, owner=owner)
        self._active[tid] = task
        save_task(tid, description, "queued")
        task._asyncio_task = asyncio.create_task(self._execute(task))
        return task

    async def _execute(self, task: ManagedTask) -> None:
        task.status = "running"
        task.progress = "planning"
        update_task_status(task.id, "running")
        try:
            res = await orchestrator.run_turn(
                task.description,
                session_id=task.session_id,
                owner=task.owner,
                confirmed=False,
                speak_reply=False,
            )
            task.result = res.reply
            task.status = "done"
            task.progress = "completed"
            update_task_status(task.id, "done", task.result)
        except asyncio.CancelledError:
            task.status = "cancelled"
            task.progress = "cancelled"
            task.result = "Task cancelled by user."
            update_task_status(task.id, "cancelled", task.result)
        except Exception as e:
            task.status = "failed"
            task.progress = "failed"
            task.result = str(e)
            update_task_status(task.id, "failed", task.result)
        finally:
            self._active.pop(task.id, None)
            self._completed.append(task)
            if len(self._completed) > 50:
                self._completed = self._completed[-50:]

    def cancel(self, task_id: str) -> bool:
        task = self._active.get(task_id)
        if not task or not task._asyncio_task:
            return False
        if not task._asyncio_task.done():
            task._asyncio_task.cancel()
            task.status = "cancelled"
            task.progress = "cancelled"
            update_task_status(task.id, "cancelled", "Task cancelled by user.")
            return True
        return False

    def list_all(self) -> Dict[str, Any]:
        db_tasks = db_get_all_tasks()
        return {
            "queued": [
                {
                    "id": t.id,
                    "description": t.description,
                    "status": t.status,
                    "progress": t.progress,
                }
                for t in self._active.values()
            ],
            "completed": db_tasks
            if db_tasks
            else [
                {
                    "id": t.id,
                    "description": t.description,
                    "status": t.status,
                    "result": t.result,
                }
                for t in self._completed[-10:]
            ],
        }


orchestrator = AgentOrchestrator()
task_manager = TaskManager()
