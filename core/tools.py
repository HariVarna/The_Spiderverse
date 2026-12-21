"""
ARACHNOS — Tool Registry, Action Permission Manager & Tool Execution Engine
Replaces fragile regex-only action detection with validated, permission-checked tools.
"""

import asyncio
import hashlib
import json
import time
from dataclasses import dataclass
from enum import Enum
from typing import Any, Callable, Dict, List, Optional, Type

from pydantic import BaseModel, Field, ValidationError


class PermissionLevel(str, Enum):
    SAFE_READ = "safe_read"
    SENSITIVE_ACTION = "sensitive_action"
    DESTRUCTIVE = "destructive"


@dataclass
class ToolSpec:
    name: str
    description: str
    param_model: Type[BaseModel]
    permission_level: PermissionLevel
    handler: Callable[[BaseModel], Any]
    timeout: float = 10.0
    result_format: str = "text"

    def to_openai_schema(self) -> Dict[str, Any]:
        schema = self.param_model.model_json_schema()
        schema.pop("title", None)
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": schema,
            },
        }


@dataclass
class ToolExecutionResult:
    tool_name: str
    status: str  # "success" | "denied" | "confirmation_required" | "duplicate_skipped" | "error"
    output: str
    error: Optional[str] = None
    requires_confirmation: bool = False


class ActionPermissionManager:
    """Enforces permission levels and explicit confirmation for sensitive/destructive actions."""

    def check(self, spec: ToolSpec, confirmed: bool = False) -> Optional[str]:
        if spec.permission_level == PermissionLevel.SAFE_READ:
            return None
        if not confirmed:
            return (
                f"Action '{spec.name}' ({spec.permission_level.value}) requires explicit user confirmation."
            )
        return None


class ToolRegistry:
    def __init__(self):
        self._tools: Dict[str, ToolSpec] = {}

    def register(self, spec: ToolSpec) -> None:
        self._tools[spec.name] = spec

    def get(self, name: str) -> Optional[ToolSpec]:
        return self._tools.get(name)

    def list_tools(self) -> List[Dict[str, Any]]:
        return [
            {
                "name": s.name,
                "description": s.description,
                "permission_level": s.permission_level.value,
                "timeout": s.timeout,
                "result_format": s.result_format,
            }
            for s in self._tools.values()
        ]

    def to_openai_tools(self) -> List[Dict[str, Any]]:
        return [s.to_openai_schema() for s in self._tools.values()]


class ToolExecutor:
    """Validates tool arguments, checks permissions, prevents duplicates, and executes safely."""

    def __init__(self, registry: ToolRegistry, permissions: ActionPermissionManager, dedup_ttl_seconds: float = 10.0):
        self.registry = registry
        self.permissions = permissions
        self.dedup_ttl_seconds = dedup_ttl_seconds
        self._recent_calls: Dict[str, float] = {}

    def _call_fingerprint(self, session_id: str, tool_name: str, args: Dict[str, Any]) -> str:
        canonical = json.dumps({"s": session_id, "t": tool_name, "a": args}, sort_keys=True)
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:24]

    async def execute(
        self,
        tool_name: str,
        raw_args: Dict[str, Any],
        session_id: str = "default",
        confirmed: bool = False,
        deduplicate: bool = True,
    ) -> ToolExecutionResult:
        spec = self.registry.get(tool_name)
        if not spec:
            return ToolExecutionResult(
                tool_name=tool_name,
                status="error",
                output="",
                error=f"Unknown tool '{tool_name}'.",
            )

        # 1. Validate arguments via Pydantic
        try:
            validated = spec.param_model(**(raw_args or {}))
        except ValidationError as e:
            return ToolExecutionResult(
                tool_name=tool_name,
                status="error",
                output="",
                error=f"Invalid arguments for '{tool_name}': {e.errors()[0].get('msg', str(e))}",
            )

        # 2. Check permissions
        perm_msg = self.permissions.check(spec, confirmed=confirmed)
        if perm_msg:
            return ToolExecutionResult(
                tool_name=tool_name,
                status="confirmation_required",
                output=f"[CONFIRMATION REQUIRED] {perm_msg}",
                requires_confirmation=True,
            )

        # 3. Prevent duplicate execution within dedup window
        fp = self._call_fingerprint(session_id, tool_name, validated.model_dump())
        now = time.time()
        if deduplicate:
            last = self._recent_calls.get(fp)
            if last is not None and (now - last) < self.dedup_ttl_seconds:
                return ToolExecutionResult(
                    tool_name=tool_name,
                    status="duplicate_skipped",
                    output=f"Skipped duplicate execution of '{tool_name}'.",
                )
            self._recent_calls[fp] = now

        # 4. Execute with timeout
        try:
            if asyncio.iscoroutinefunction(spec.handler):
                res = await asyncio.wait_for(spec.handler(validated), timeout=spec.timeout)
            else:
                loop = asyncio.get_running_loop()
                res = await asyncio.wait_for(
                    loop.run_in_executor(None, spec.handler, validated),
                    timeout=spec.timeout,
                )
            out_str = str(res)
            if out_str.startswith("[DENIED]"):
                return ToolExecutionResult(tool_name=tool_name, status="denied", output=out_str, error=out_str)
            return ToolExecutionResult(tool_name=tool_name, status="success", output=out_str)
        except asyncio.TimeoutError:
            return ToolExecutionResult(
                tool_name=tool_name,
                status="error",
                output="",
                error=f"Tool '{tool_name}' timed out after {spec.timeout}s.",
            )
        except Exception as e:
            return ToolExecutionResult(
                tool_name=tool_name,
                status="error",
                output="",
                error=f"Tool '{tool_name}' failed: {e}",
            )


# ── Parameter Schemas & Built-in Tool Registration ─────────────────────────────
class SearchWebParams(BaseModel):
    query: str = Field(..., min_length=1, max_length=300)
    max_results: int = Field(5, ge=1, le=10)


class SearchFilesParams(BaseModel):
    query: str = Field(..., min_length=1, max_length=200)
    folder: Optional[str] = Field(None, max_length=260)


class ListFolderParams(BaseModel):
    folder: str = Field("downloads", min_length=1, max_length=40)


class ReadFileParams(BaseModel):
    path: str = Field(..., min_length=1, max_length=400)


class OpenAppParams(BaseModel):
    app: str = Field(..., min_length=1, max_length=100)


class OpenUrlParams(BaseModel):
    url: str = Field(..., min_length=4, max_length=500)


class MediaControlParams(BaseModel):
    action: str = Field(..., pattern="^(play_pause|next|prev|stop|now_playing)$")


class SetVolumeParams(BaseModel):
    level: int = Field(..., ge=0, le=100)


class NotionSearchParams(BaseModel):
    query: str = Field("", max_length=200)


class NotionPageParams(BaseModel):
    page_id: str = Field(..., min_length=1, max_length=100)


class AddReminderParams(BaseModel):
    title: str = Field(..., min_length=1, max_length=200)
    remind_at_iso: str = Field(..., min_length=10, max_length=40)


class EmptyParams(BaseModel):
    pass


class TypeTextParams(BaseModel):
    text: str = Field(..., min_length=1, max_length=1000)


def build_default_registry() -> ToolRegistry:
    reg = ToolRegistry()

    from modules.search import search_web
    from modules.files import search_files, list_folder, read_file
    from modules.apps import (
        open_app, open_url, play_pause, next_track, prev_track,
        stop_music, get_now_playing, set_volume,
    )
    from modules.notion_api import search_notion, list_databases, get_page_content
    from modules.calendar_reminders import add_reminder, get_pending_reminders
    from modules.automation import type_text

    reg.register(ToolSpec(
        name="search_web",
        description="Search the web for real-time news, weather, prices, or current facts.",
        param_model=SearchWebParams,
        permission_level=PermissionLevel.SAFE_READ,
        handler=lambda p: search_web(p.query, p.max_results),
        timeout=12.0,
    ))
    reg.register(ToolSpec(
        name="search_files",
        description="Search for files by name inside whitelisted user folders.",
        param_model=SearchFilesParams,
        permission_level=PermissionLevel.SAFE_READ,
        handler=lambda p: search_files(p.query, p.folder),
    ))
    reg.register(ToolSpec(
        name="list_folder",
        description="List files and subfolders in a whitelisted folder (downloads, documents, desktop, pictures, music, videos).",
        param_model=ListFolderParams,
        permission_level=PermissionLevel.SAFE_READ,
        handler=lambda p: list_folder(p.folder),
    ))
    reg.register(ToolSpec(
        name="read_file",
        description="Read text contents of a whitelisted file.",
        param_model=ReadFileParams,
        permission_level=PermissionLevel.SAFE_READ,
        handler=lambda p: read_file(p.path),
    ))
    reg.register(ToolSpec(
        name="search_notion",
        description="Search Notion pages or list shared Notion databases when query is empty.",
        param_model=NotionSearchParams,
        permission_level=PermissionLevel.SAFE_READ,
        handler=lambda p: search_notion(p.query) if p.query.strip() else list_databases(),
        timeout=12.0,
    ))
    reg.register(ToolSpec(
        name="get_notion_page",
        description="Read block text content of a Notion page by ID.",
        param_model=NotionPageParams,
        permission_level=PermissionLevel.SAFE_READ,
        handler=lambda p: get_page_content(p.page_id),
        timeout=12.0,
    ))
    reg.register(ToolSpec(
        name="list_reminders",
        description="List all pending reminders.",
        param_model=EmptyParams,
        permission_level=PermissionLevel.SAFE_READ,
        handler=lambda _: json.dumps(get_pending_reminders()),
        result_format="json",
    ))
    reg.register(ToolSpec(
        name="add_reminder",
        description="Schedule a reminder at an ISO 8601 datetime string.",
        param_model=AddReminderParams,
        permission_level=PermissionLevel.SAFE_READ,
        handler=lambda p: add_reminder(p.title, p.remind_at_iso),
    ))
    reg.register(ToolSpec(
        name="media_control",
        description="Control media playback (play_pause, next, prev, stop, now_playing).",
        param_model=MediaControlParams,
        permission_level=PermissionLevel.SENSITIVE_ACTION,
        handler=lambda p: {
            "play_pause": play_pause,
            "next": next_track,
            "prev": prev_track,
            "stop": stop_music,
            "now_playing": get_now_playing,
        }[p.action](),
    ))
    reg.register(ToolSpec(
        name="set_volume",
        description="Set system audio volume (0 to 100).",
        param_model=SetVolumeParams,
        permission_level=PermissionLevel.SENSITIVE_ACTION,
        handler=lambda p: set_volume(p.level),
    ))
    reg.register(ToolSpec(
        name="open_app",
        description="Open a browser shortcut or local application.",
        param_model=OpenAppParams,
        permission_level=PermissionLevel.SENSITIVE_ACTION,
        handler=lambda p: open_app(p.app),
    ))
    reg.register(ToolSpec(
        name="open_url",
        description="Open an http/https URL in the browser.",
        param_model=OpenUrlParams,
        permission_level=PermissionLevel.SENSITIVE_ACTION,
        handler=lambda p: open_url(p.url),
    ))
    reg.register(ToolSpec(
        name="type_text",
        description="Type text into the active desktop window.",
        param_model=TypeTextParams,
        permission_level=PermissionLevel.DESTRUCTIVE,
        handler=lambda p: type_text(p.text),
    ))
    return reg


tool_registry = build_default_registry()
permission_manager = ActionPermissionManager()
tool_executor = ToolExecutor(tool_registry, permission_manager)
