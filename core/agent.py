"""
SPIDEY — Thin API Router (Phase 2 Intelligence Engine V2 + Phase 1 Security)
"""

import uuid
from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel

from core.auth import (
    check_login_rate_limit,
    clear_failed_logins,
    create_access_token,
    extract_bearer_token,
    record_failed_login,
    require_auth,
    revoke_token,
    verify_password,
)
from core.config import settings
from core.llm import LLMProviderError
from core.memory import (
    delete_fact,
    get_all_facts,
    get_full_profile,
    get_memory_categories,
    get_session_conversations,
    get_stats,
    save_fact,
    search_memories,
    set_profile,
    update_fact,
)
from core.orchestrator import orchestrator, task_manager
from core.sessions import session_manager
from core.tools import tool_executor, tool_registry
from core.voice import get_voice_status, set_muted, speak, stop_speaking
from modules.apps import get_available_apps, open_app
from modules.files import list_folder, search_files
from modules.notion_api import list_databases, search_notion

agent_router = APIRouter()
_start_time = datetime.now()
wake_last_trigger = None
_screen_consent_active = False
_screen_consent_cfg: dict = {"mode": "full", "monitor": 1, "region": None}


# ── Models ─────────────────────────────────────────────────────────────────────
class ChatRequest(BaseModel):
    message: str
    stream: bool = True
    session_id: str = "default"
    confirmed: bool = False


class ChatResponse(BaseModel):
    id: str
    response: str
    timestamp: str
    session_id: str = "default"
    actions: list = []


class TaskRequest(BaseModel):
    description: str
    session_id: str = "default"


class FactRequest(BaseModel):
    fact: str
    category: str = "general"
    importance: int = 5


class FactUpdateRequest(BaseModel):
    fact: Optional[str] = None
    category: Optional[str] = None
    importance: Optional[int] = None


class ProfileRequest(BaseModel):
    key: str
    value: str


class SessionCreateRequest(BaseModel):
    session_id: Optional[str] = None
    title: str = "Terminal Session"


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
    requires_auth: bool = True


class LoginRequest(BaseModel):
    password: str


class LoginResponse(BaseModel):
    token: str
    status: str
    owner: str


class VisionConsentRequest(BaseModel):
    active: bool
    mode: str = "full"  # "full" | "region"
    monitor: int = 1
    region: Optional[dict] = None


class AutomationExecuteRequest(BaseModel):
    action: str
    params: dict = {}
    confirm: bool = False
    timeout: float = 5.0


class ToolExecuteRequest(BaseModel):
    tool: str
    arguments: dict = {}
    session_id: str = "default"
    confirm: bool = False


# ── Authentication ─────────────────────────────────────────────────────────────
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
async def logout(request: Request, auth_user=Depends(require_auth)):
    """Revoke the current Bearer token."""
    token = extract_bearer_token(request)
    if token:
        revoke_token(token)
    return {"status": "logged_out"}


@agent_router.get("/auth/check")
async def check_auth(auth_user=Depends(require_auth)):
    return {"authenticated": True, "owner": auth_user.get("sub", settings.OWNER_NAME)}


# ── Status ─────────────────────────────────────────────────────────────────────
@agent_router.get("/integrations/status")
async def integrations_status(auth_user=Depends(require_auth)):
    """Return non-secret configuration and readiness status for all integrations."""
    from core.voice import PIPER_MODEL
    from modules.wake import get_wake_status
    wake_st = get_wake_status()
    return {
        "groq": {
            "configured": bool(settings.GROQ_API_KEY),
            "provider": "groq",
            "model": settings.MODEL,
            "vision_model": settings.VISION_MODEL,
        },
        "elevenlabs": {
            "configured": bool(settings.ELEVENLABS_API_KEY),
            "provider": settings.VOICE_PROVIDER,
            "piper_fallback": PIPER_MODEL.exists(),
        },
        "tavily": {
            "configured": bool(settings.TAVILY_API_KEY),
        },
        "telegram": {
            "configured": bool(settings.TELEGRAM_BOT_TOKEN and settings.TELEGRAM_USER_ID),
            "bot_token_set": bool(settings.TELEGRAM_BOT_TOKEN),
            "user_id_set": bool(settings.TELEGRAM_USER_ID),
        },
        "notion": {
            "configured": bool(settings.NOTION_TOKEN),
        },
        "wake": wake_st,
    }


@agent_router.get("/status", response_model=StatusResponse)
async def get_status(session_id: str = "default", auth_user=Depends(require_auth)):
    owner = auth_user.get("sub", settings.OWNER_NAME)
    uptime = datetime.now() - _start_time
    h, r = divmod(int(uptime.total_seconds()), 3600)
    m = r // 60
    try:
        turns = len(session_manager.get_history(session_id, owner=owner))
    except PermissionError:
        turns = 0
    return StatusResponse(
        status="online",
        agent=settings.AGENT_NAME,
        owner=settings.OWNER_NAME,
        model=settings.MODEL,
        queue_depth=task_manager.queue_depth(),
        history_turns=turns,
        uptime=f"{h:02d}:{m:02d}h",
        memory=get_stats(),
        wake_listening=True,
    )


# ── Chat & Sessions ────────────────────────────────────────────────────────────
@agent_router.post("/chat")
async def chat(req: ChatRequest, auth_user=Depends(require_auth)):
    if not settings.GROQ_API_KEY:
        raise HTTPException(status_code=500, detail="GROQ_API_KEY not set in .env")
    owner = auth_user.get("sub", settings.OWNER_NAME)
    try:
        session_manager.ensure_session(req.session_id, owner=owner)
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e))

    if req.stream:
        return StreamingResponse(
            orchestrator.stream_turn(
                req.message,
                session_id=req.session_id,
                owner=owner,
                confirmed=req.confirmed,
            ),
            media_type="text/event-stream",
        )

    try:
        result = await orchestrator.run_turn(
            req.message,
            session_id=req.session_id,
            owner=owner,
            confirmed=req.confirmed,
        )
        return ChatResponse(
            id=str(uuid.uuid4()),
            response=result.reply,
            timestamp=datetime.now().isoformat(),
            session_id=result.session_id,
            actions=result.actions,
        )
    except LLMProviderError as e:
        raise HTTPException(status_code=e.status_code, detail=str(e))


@agent_router.get("/history")
async def get_history(session_id: str = "default", limit: int = 24, auth_user=Depends(require_auth)):
    owner = auth_user.get("sub", settings.OWNER_NAME)
    try:
        session_manager.ensure_session(session_id, owner=owner)
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e))
    return {"session_id": session_id, "history": get_session_conversations(session_id=session_id, limit=limit)}


@agent_router.delete("/history")
async def clear_history(session_id: str = "default", auth_user=Depends(require_auth)):
    owner = auth_user.get("sub", settings.OWNER_NAME)
    try:
        session_manager.clear_session(session_id, owner=owner)
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e))
    return {"status": "cleared", "session_id": session_id}


@agent_router.get("/sessions")
async def list_sessions(auth_user=Depends(require_auth)):
    owner = auth_user.get("sub", settings.OWNER_NAME)
    return {"sessions": session_manager.list_sessions(owner=owner)}


@agent_router.post("/sessions")
async def create_session(req: SessionCreateRequest, auth_user=Depends(require_auth)):
    owner = auth_user.get("sub", settings.OWNER_NAME)
    sid = req.session_id or str(uuid.uuid4())[:8]
    try:
        meta = session_manager.ensure_session(sid, owner=owner, title=req.title)
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e))
    return {"session": meta}


@agent_router.delete("/sessions/{session_id}")
async def delete_session(session_id: str, auth_user=Depends(require_auth)):
    owner = auth_user.get("sub", settings.OWNER_NAME)
    try:
        deleted = session_manager.delete_session(session_id, owner=owner)
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e))
    if not deleted:
        raise HTTPException(status_code=404, detail="Session not found")
    return {"status": "deleted", "session_id": session_id}


# ── Tools ──────────────────────────────────────────────────────────────────────
@agent_router.get("/tools")
async def list_tools(auth_user=Depends(require_auth)):
    return {"tools": tool_registry.list_tools()}


@agent_router.post("/tools/execute")
async def execute_tool(req: ToolExecuteRequest, auth_user=Depends(require_auth)):
    res = await tool_executor.execute(
        tool_name=req.tool,
        raw_args=req.arguments,
        session_id=req.session_id,
        confirmed=req.confirm,
        deduplicate=False,
    )
    if res.status == "confirmation_required":
        raise HTTPException(status_code=403, detail=res.output)
    return {
        "tool": res.tool_name,
        "status": res.status,
        "output": res.output,
        "error": res.error,
    }


# ── Direct Action Endpoints ────────────────────────────────────────────────────
@agent_router.get("/files/search")
async def api_search_files(q: str, folder: Optional[str] = None, auth_user=Depends(require_auth)):
    return {"results": search_files(q, folder=folder)}


@agent_router.get("/files/list")
async def api_list_folder(folder: str = "downloads", auth_user=Depends(require_auth)):
    return {"contents": list_folder(folder)}


@agent_router.post("/apps/open")
async def api_open_app(body: dict, auth_user=Depends(require_auth)):
    return {"result": open_app(body.get("app", ""))}


@agent_router.get("/apps/list")
async def api_list_apps(auth_user=Depends(require_auth)):
    return {"apps": get_available_apps()}


@agent_router.get("/notion/search")
async def api_notion_search(q: str, auth_user=Depends(require_auth)):
    return {"results": search_notion(q)}


@agent_router.get("/notion/databases")
async def api_notion_databases(auth_user=Depends(require_auth)):
    return {"databases": list_databases()}


# ── Vision & Automation ────────────────────────────────────────────────────────
@agent_router.post("/vision/consent")
async def api_vision_consent(req: VisionConsentRequest, auth_user=Depends(require_auth)):
    global _screen_consent_active, _screen_consent_cfg
    _screen_consent_active = bool(req.active)
    if _screen_consent_active:
        _screen_consent_cfg = {
            "mode": req.mode,
            "monitor": req.monitor,
            "region": req.region if req.mode == "region" else None,
        }
    else:
        _screen_consent_cfg = {"mode": "full", "monitor": 1, "region": None}
    return {"screen_consent": _screen_consent_active, "config": _screen_consent_cfg}


@agent_router.get("/vision/monitors")
async def api_vision_monitors(auth_user=Depends(require_auth)):
    from modules.vision import list_monitors
    return {"monitors": list_monitors()}


@agent_router.get("/vision/screenshot")
async def api_screenshot_vision(auth_user=Depends(require_auth)):
    if not _screen_consent_active:
        raise HTTPException(status_code=403, detail="Screen presentation is not active. Explicit consent required.")
    from modules.vision import ScreenCaptureError, capture_screen_bytes
    try:
        img_bytes = capture_screen_bytes(
            monitor=_screen_consent_cfg.get("monitor", 1),
            region=_screen_consent_cfg.get("region"),
        )
        return Response(content=img_bytes, media_type="image/jpeg")
    except ScreenCaptureError as e:
        raise HTTPException(status_code=503, detail=str(e))


@agent_router.post("/vision/analyze")
async def api_analyze_vision(
    prompt: str = "Describe what is on screen",
    consent: bool = False,
    monitor: int = 1,
    auth_user=Depends(require_auth),
):
    if not _screen_consent_active and not consent:
        raise HTTPException(status_code=403, detail="Screen capture consent required.")
    from modules.vision import analyze_screen
    return {"analysis": analyze_screen(prompt, monitor=monitor, region=_screen_consent_cfg.get("region"))}


@agent_router.get("/automation/capabilities")
async def api_automation_capabilities(auth_user=Depends(require_auth)):
    from modules.automation import interaction_service
    return interaction_service.detect_capabilities()


@agent_router.post("/automation/execute")
async def api_automation_execute(req: AutomationExecuteRequest, auth_user=Depends(require_auth)):
    from modules.automation import interaction_service
    res = interaction_service.execute(req.action, req.params, confirmed=req.confirm, timeout=req.timeout)
    if res.requires_confirmation:
        raise HTTPException(status_code=403, detail=res.message)
    return {
        "ok": res.ok,
        "action": res.action,
        "level": res.level.value,
        "message": res.message,
        "data": res.data,
    }


@agent_router.get("/automation/log")
async def api_automation_log(auth_user=Depends(require_auth)):
    from modules.automation import interaction_service
    return {"log": interaction_service.get_execution_log()}


@agent_router.post("/automation/cancel")
async def api_automation_cancel(auth_user=Depends(require_auth)):
    from modules.automation import interaction_service
    interaction_service.cancel()
    return {"status": "cancel_requested"}


@agent_router.post("/automation/type")
async def api_voice_typing(body: dict, auth_user=Depends(require_auth)):
    if not body.get("confirm"):
        raise HTTPException(
            status_code=403,
            detail="Explicit confirmation (confirm=true) required for keyboard automation.",
        )
    from modules.automation import type_text
    return {"result": type_text(body.get("text", ""))}


@agent_router.post("/reminders/add")
async def api_add_reminder(body: dict, auth_user=Depends(require_auth)):
    from modules.calendar_reminders import add_reminder
    return {"result": add_reminder(body.get("title", ""), body.get("time", ""))}


@agent_router.get("/reminders/list")
async def api_list_reminders(auth_user=Depends(require_auth)):
    from modules.calendar_reminders import get_pending_reminders
    return {"reminders": get_pending_reminders()}


# ── Wake Word ──────────────────────────────────────────────────────────────────
@agent_router.post("/wake/trigger")
async def wake_trigger(req: WakeTrigger, auth_user=Depends(require_auth)):
    global wake_last_trigger
    wake_last_trigger = datetime.now().isoformat()
    greeting = "Yeah boss, I'm here. What do you need?"
    speak(greeting)
    return {"status": "triggered", "response": greeting}


@agent_router.get("/wake/status")
async def wake_status(auth_user=Depends(require_auth)):
    from modules.wake import get_wake_status
    st = get_wake_status()
    if wake_last_trigger and not st.get("last_trigger"):
        st["last_trigger"] = wake_last_trigger
    return st


# ── Memory Management V2 ───────────────────────────────────────────────────────
@agent_router.post("/memory/fact")
async def add_fact(req: FactRequest, auth_user=Depends(require_auth)):
    return {"id": save_fact(req.fact, req.category, importance=req.importance), "fact": req.fact}


@agent_router.get("/memory/facts")
async def list_facts(auth_user=Depends(require_auth)):
    return {"facts": get_all_facts()}


@agent_router.get("/memory/search")
async def search_memory_route(q: str = "", category: Optional[str] = None, limit: int = 20, auth_user=Depends(require_auth)):
    return {"results": search_memories(query=q, category=category, limit=limit)}


@agent_router.put("/memory/fact/{fact_id}")
async def edit_fact_route(fact_id: str, req: FactUpdateRequest, auth_user=Depends(require_auth)):
    ok = update_fact(fact_id, fact=req.fact, category=req.category, importance=req.importance)
    if not ok:
        raise HTTPException(status_code=404, detail="Memory fact not found")
    return {"status": "updated", "id": fact_id}


@agent_router.delete("/memory/fact/{fact_id}")
async def delete_fact_route(fact_id: str, auth_user=Depends(require_auth)):
    ok = delete_fact(fact_id)
    if not ok:
        raise HTTPException(status_code=404, detail="Memory fact not found")
    return {"status": "deleted", "id": fact_id}


@agent_router.get("/memory/categories")
async def memory_categories_route(auth_user=Depends(require_auth)):
    return {"categories": get_memory_categories()}


@agent_router.post("/memory/profile")
async def update_profile(req: ProfileRequest, auth_user=Depends(require_auth)):
    set_profile(req.key, req.value)
    return {"key": req.key, "value": req.value}


@agent_router.get("/memory/profile")
async def get_profile_route(auth_user=Depends(require_auth)):
    return {"profile": get_full_profile()}


@agent_router.get("/memory/stats")
async def memory_stats(auth_user=Depends(require_auth)):
    return get_stats()


# ── Voice ──────────────────────────────────────────────────────────────────────
@agent_router.post("/voice/mute")
async def mute(auth_user=Depends(require_auth)):
    set_muted(True)
    return {"status": "muted"}


@agent_router.post("/voice/unmute")
async def unmute(auth_user=Depends(require_auth)):
    set_muted(False)
    return {"status": "unmuted"}


@agent_router.post("/voice/stop")
async def voice_stop(auth_user=Depends(require_auth)):
    stop_speaking()
    return {"status": "stopped"}


@agent_router.get("/voice/status")
async def voice_status(auth_user=Depends(require_auth)):
    return get_voice_status()


# ── Tasks ──────────────────────────────────────────────────────────────────────
@agent_router.post("/task")
async def create_task(req: TaskRequest, auth_user=Depends(require_auth)):
    owner = auth_user.get("sub", settings.OWNER_NAME)
    task = task_manager.create(req.description, session_id=req.session_id, owner=owner)
    return {"id": task.id, "status": task.status}


@agent_router.post("/tasks/{task_id}/cancel")
async def cancel_task(task_id: str, auth_user=Depends(require_auth)):
    cancelled = task_manager.cancel(task_id)
    if not cancelled:
        raise HTTPException(status_code=404, detail="Active task not found or already finished")
    return {"id": task_id, "status": "cancelled"}


@agent_router.get("/tasks")
async def get_tasks(auth_user=Depends(require_auth)):
    return task_manager.list_all()


# ── Settings ───────────────────────────────────────────────────────────────────
class SettingsUpdateRequest(BaseModel):
    OWNER_NAME: Optional[str] = None
    GROQ_API_KEY: Optional[str] = None
    ELEVENLABS_API_KEY: Optional[str] = None
    TAVILY_API_KEY: Optional[str] = None
    NOTION_TOKEN: Optional[str] = None
    TELEGRAM_BOT_TOKEN: Optional[str] = None
    TELEGRAM_USER_ID: Optional[str] = None
    WEB_PASSWORD: Optional[str] = None
    DATABASE_URL: Optional[str] = None


def _mask_key(key: str) -> str:
    if not key:
        return ""
    if len(key) <= 8:
        return "*" * len(key)
    return key[:4] + "..." + key[-4:]


@agent_router.get("/settings")
async def get_settings(auth_user=Depends(require_auth)):
    return {
        "OWNER_NAME": settings.OWNER_NAME,
        "GROQ_API_KEY": _mask_key(settings.GROQ_API_KEY),
        "ELEVENLABS_API_KEY": _mask_key(settings.ELEVENLABS_API_KEY),
        "TAVILY_API_KEY": _mask_key(settings.TAVILY_API_KEY),
        "NOTION_TOKEN": _mask_key(settings.NOTION_TOKEN),
        "TELEGRAM_BOT_TOKEN": _mask_key(settings.TELEGRAM_BOT_TOKEN),
        "TELEGRAM_USER_ID": str(settings.TELEGRAM_USER_ID),
        "WEB_PASSWORD": "***" if settings.WEB_PASSWORD else "",
        "DATABASE_URL": _mask_key(settings.DATABASE_URL),
    }


@agent_router.post("/settings")
async def update_settings(req: SettingsUpdateRequest, auth_user=Depends(require_auth)):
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
