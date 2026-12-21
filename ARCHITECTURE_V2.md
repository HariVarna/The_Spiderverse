# ARACHNOS / SPIDEY — V2 Target Architecture

## 1. Design Principles

1. **Local-First & Cross-Platform:** First-class support for Windows and Linux (and macOS where applicable), with graceful degradation in headless/Docker/cloud environments (`DESKTOP_MODE=false`).
2. **Preserve Working Functionality:** Keep the FastAPI + Uvicorn core, SQLite/PostgreSQL dual-backend memory, Groq LLM, ElevenLabs/Piper TTS, Tavily search, Telegram bot, and hacker-terminal Web UI.
3. **Zero Global Mutable State in Routes:** Encapsulate conversation sessions, task queues, and runtime settings in explicit service objects with async-safe locking.
4. **Fail-Closed Security:** Every sensitive API route protected by `require_auth`, no hardcoded default secrets, strict CORS, and sanitized frontend rendering.

---

## 2. Module Disposition Matrix

| Current File | V2 Disposition | Rationale & Action |
|---|---|---|
| `main.py` | **Refactor** | Keep as entry point; use FastAPI `lifespan` context manager instead of `__main__`-only startup hooks; restrict CORS; conditionally load desktop-only modules (`wake`, `vision`, `automation`). |
| `core/config.py` | **Refactor** | Convert `SYSTEM_PROMPT` to dynamic builder (OS-aware); auto-generate `SECRET_KEY` if missing; add `NOTION_TOKEN`, `GROQ_MODEL`, `GROQ_VISION_MODEL`, `CORS_ORIGINS`, `DESKTOP_MODE`. |
| `core/auth.py` | **Refactor** | Remove `?access_token=` query param support; add per-IP login rate limiter; keep zero-dependency HMAC-SHA256 JWT. |
| `core/memory.py` | **Refactor (Split DB + Repository)** | Add SQLite WAL mode + `busy_timeout`; add `psycopg2.pool.ThreadedConnectionPool` for Postgres; add FTS5/indexed search and session-scoped `conversation_history` persistence. |
| `core/voice.py` | **Keep & Harden** | Keep ElevenLabs + Piper + SAPI/espeak fallback + `_SPEAK_LOCK`; replace fixed 3s WMP sleep with proper playback wait; avoid PowerShell CLI string interpolation. |
| `core/agent.py` | **Split into Services + Routers** | Break 500+ line monolith into thin API routers (`routers/chat.py`, `routers/memory.py`, `routers/system.py`, `routers/integrations.py`) and reusable services (`services/llm.py`, `services/tools.py`, `services/tasks.py`). |
| `modules/search.py` | **Refactor to Async** | Convert `urllib.request` to `httpx.AsyncClient` so searches don't block or need thread-pool wrappers. |
| `modules/notion_api.py` | **Refactor to Async** | Convert `urllib.request` to `httpx.AsyncClient`; wire `get_page_content()` into tool registry and API router. |
| `modules/files.py` | **Keep & Harden** | Fix `search_files(folder=...)` whitelist check; expand allowed text MIME types (`.json`, `.js`, `.md`, `.yaml`); wire `read_file` and `open_file` to tool registry. |
| `modules/apps.py` | **Refactor (Clean Dead Code)** | Delete duplicate unreachable code (lines 185–231); remove `shell=True`; unify OS app launching. |
| `modules/automation.py` | **Keep & Harden** | Fix Windows `SendKeys` special-character escaping (`+^%~()[]{}`); wire `press_hotkey` safely. |
| `modules/vision.py` | **Refactor** | Make `VISION_MODEL` configurable; move blocking HTTP call to `httpx.AsyncClient`; gate `/api/vision/screenshot` behind `require_auth`. |
| `modules/calendar_reminders.py` | **Keep & Enhance** | Replace bare `except: pass` with structured logging; add reminder completion/deletion and natural-language time parsing; reuse async/safe Telegram notifier. |
| `modules/telegram_bot.py` | **Refactor** | Fail-closed `ALLOWED_ID` check; fallback to plain text when Markdown parse fails (HTTP 400); use `httpx` async polling or bounded worker queue; reload config dynamically. |
| `modules/wake.py` | **Refactor (Optional Desktop Service)** | Make `SpeechRecognition`/`PyAudio` optional; capture post-wake utterance and forward to chat pipeline instead of static greeting only. |
| `ui/index.html`, `ui/app.js`, `ui/sw.js` | **Refactor** | Add DOMPurify sanitization; load `GET /api/history` on boot; fetch `/api/vision/screenshot` via `authFetch` Blob URL; add Reminders/Notion/Vision controls; add SRI hashes or vendor JS locally. |

---

## 3. Target V2 Directory & Layering

```text
ARACHNOS/
├── main.py                     # FastAPI app, lifespan startup/shutdown, CORS, static mount
├── core/
│   ├── config.py               # Typed settings, dynamic prompt, secret key bootstrap
│   ├── auth.py                 # JWT auth, rate-limited login, require_auth dependency
│   ├── db.py                   # SQLite (WAL) / Postgres (ThreadedConnectionPool) + schema init
│   ├── memory.py               # Conversation, facts, profile, tasks, reminders repositories
│   └── voice.py                # Serialized TTS (ElevenLabs -> Piper -> SAPI/espeak)
├── services/
│   ├── llm.py                  # Async Groq client (chat, streaming, tool-calling)
│   ├── tools.py                # Unified tool registry wrapping files, apps, search, notion, vision, reminders
│   └── tasks.py                # Async background task runner with bounded queue
├── routers/
│   ├── auth_router.py          # /api/auth/login, /api/auth/check, /api/auth/config
│   ├── chat_router.py          # /api/chat, /api/history (GET/DELETE)
│   ├── memory_router.py        # /api/memory/facts, /api/memory/profile, /api/memory/stats
│   ├── tools_router.py         # /api/files/*, /api/apps/*, /api/notion/*, /api/vision/*, /api/reminders/*
│   └── system_router.py        # /api/status, /api/tasks, /api/settings, /api/voice/*, /api/wake/*
├── modules/                    # Domain adapters (search, files, apps, automation, vision, notion, telegram, wake, reminders)
└── ui/                         # Sanitized terminal SPA + network-first PWA service worker
```

---

## 4. Key Architectural Improvements

1. **LLM Tool Calling Replacing Regex Guessing:**
   Instead of brittle regexes in `_detect_action()`, `core/tools.py` exposes JSON tool schemas (`search_web`, `search_files`, `read_file`, `list_folder`, `open_app`, `open_url`, `media_control`, `set_volume`, `add_reminder`, `list_reminders`, `search_notion`, `get_notion_page`, `type_text`) to Groq's `tools` API, with Pydantic argument validation, permission levels (`SAFE_READ`, `SENSITIVE_ACTION`, `DESTRUCTIVE`), explicit confirmation enforcement, and duplicate-execution prevention.
2. **DB-Backed Session History:**
   In `core/sessions.py`, conversation turns are isolated by `session_id` and `owner`, persisted to `conversations` and `sessions` tables, and restored from DB on startup/cache miss.
3. **LLM Provider Abstraction:**
   `core/llm.py` implements `LLMProvider` (`OpenAICompatibleProvider`, `GroqProvider`, `LLMProviderManager`) with centralized timeouts, exponential-backoff retries on retryable status codes, normalized `LLMProviderError`, and explicit provider selection (never silently switching providers).
4. **Memory Engine V2:**
   `core/memory.py` implements idempotent versioned `schema_migrations` (v1–v2), SQLite WAL mode, structured categories (`identity`, `preference`, `fact`, `project`, `goal`, `technical`, `episodic`, `session`, `general`), IDF-weighted keyword + recency + importance scoring, optional `SemanticScorer` hook, duplicate detection, full CRUD (`/api/memory/search`, `PUT/DELETE /api/memory/fact/{id}`, `/api/memory/categories`), and retention pruning.
5. **Observable Orchestration & Task Cancellation:**
   `core/orchestrator.py` implements `ContextManager`, `AgentOrchestrator` (`run_turn` / `stream_turn`), and `TaskManager` with progress tracking and `POST /api/tasks/{id}/cancel`.

---

## 5. Phase 2 Verification

- **Test Command:** `.\.venv\Scripts\python.exe -m pytest -v tests/test_security.py tests/test_intelligence_v2.py`
- **Result:** **43 passed** (37 Phase 1 security tests + 6 Phase 2 intelligence/memory/session/tool/task tests).
