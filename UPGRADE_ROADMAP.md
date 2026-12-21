# ARACHNOS / SPIDEY — V2 Upgrade Roadmap

Each phase is independently executable, backward-compatible with existing `.env` and `data/memory.db`, and includes explicit dependencies and acceptance criteria.

---

## Phase 1: Critical Security Hardening & Config Hygiene
**Depends on:** None (Phase 0 Audit)  
**Scope:**
- Lock down all unauthenticated endpoints (`/api/vision/screenshot`, `/api/status`, `/api/tasks`, `/api/history`, `/api/voice/*`, `/api/wake/*`) with `Depends(require_auth)`.
- Add unauthenticated `GET /api/auth/config` returning only `{"requires_auth": bool}` for login modal detection.
- Remove `?access_token=` query-parameter auth from `core/auth.py`; add per-IP login rate limiting.
- Auto-generate `SECRET_KEY` if unset; warn/restrict binding when `WEB_PASSWORD` is default/unset; add missing keys to `.env.example`.
- Restrict CORS `allow_origins` in `main.py`.
- Fix stored XSS in `ui/app.js` (DOMPurify for `marked.parse()`, `escapeHtml()` for memory/task/profile fields) and update `toggleScreenPresent()` to fetch screenshots with `authFetch`.
- Fix `modules/telegram_bot.py` fail-closed `ALLOWED_ID` check.

**Acceptance Criteria:**
- Unauthenticated `GET /api/vision/screenshot`, `DELETE /api/history`, `GET /api/tasks` all return `401 Unauthorized` when `WEB_PASSWORD` is set.
- `POST /api/auth/login` returns `429 Too Many Requests` after repeated failed attempts.
- Script tags in memory facts, tasks, or chat responses do not execute in the browser.
- Screen presentation mode continues to work when authenticated.

---

## Phase 2: Codebase Cleanup, Bug Fixes & Dependency Alignment
**Depends on:** Phase 1  
**Scope:**
- Remove duplicate/unreachable code in `modules/apps.py` (lines 185–231) and eliminate `shell=True`.
- Fix `modules/files.py` `search_files(folder=...)` whitelist enforcement and expand readable text MIME types (`.json`, `.js`, `.md`, `.yaml`).
- Fix `modules/automation.py` `SendKeys` escaping and PowerShell stdin passing (also in `core/voice.py:_speak_espeak`).
- Fix `modules/telegram_bot.py` Markdown parse error fallback (retry as plain text on HTTP 400).
- Add `GET /api/history` endpoint and load recent history in `ui/app.js` on startup.
- Clean up `requirements.txt` (remove unused `groq` or use it; add `requirements-desktop.txt` for `Pillow`, `mss`, `pyautogui`, `SpeechRecognition`).
- Update `core/config.py` `SYSTEM_PROMPT` to dynamically reflect actual OS and `OWNER_NAME`, and add `NOTION_TOKEN` + `GROQ_VISION_MODEL` to `Settings`.

**Acceptance Criteria:**
- Zero dead/duplicate functions in `modules/apps.py`.
- `GET /api/history` returns recent turns and populates Web UI after page refresh.
- Telegram replies containing code blocks or underscores deliver reliably without `400 can't parse entities`.
- `search_files(q, folder="/etc")` returns `[DENIED]`.

---

## Phase 3: Service Layer Refactoring & Async I/O
**Depends on:** Phase 2  
**Scope:**
- Split `core/agent.py` into `services/llm.py`, `services/tools.py`, `services/tasks.py`, and modular `routers/` (`auth`, `chat`, `memory`, `tools`, `system`).
- Move `main.py` startup/shutdown into FastAPI `lifespan` manager with `DESKTOP_MODE` flag for headless/Docker/Render deployments.
- Convert synchronous `urllib.request` calls in `modules/search.py`, `modules/notion_api.py`, `modules/vision.py`, and `modules/telegram_bot.py` to async `httpx` (or clean executor isolation).
- Add `core/db.py` with SQLite WAL mode + `busy_timeout` and PostgreSQL `ThreadedConnectionPool`.
- Scope `conversation_history` by `session_id` (`web`, `telegram`) and persist/hydrate from DB; fix orphaned user turns on LLM failure.

**Acceptance Criteria:**
- Concurrent requests to `/api/vision/analyze` or `/api/notion/search` do not block `/health` or `/api/chat`.
- Restarting the server preserves recent conversation context per channel.
- Failed Groq API calls do not leave orphaned user turns in history.
- `main.py` runs cleanly with `DESKTOP_MODE=false` inside Docker.

---

## Phase 4: AI Capabilities, Memory Upgrade & UI Parity
**Depends on:** Phase 3  
**Scope:**
- Replace regex `_detect_action()` with structured Groq tool-calling (`services/tools.py`), wiring previously unused functions (`files.read_file`, `files.open_file`, `apps.open_url`, `notion_api.get_page_content`, `automation.press_hotkey`).
- Upgrade `core/memory.py` retrieval to SQLite FTS5 / Postgres full-text search with token-budgeted context assembly (replacing `[:500]` slice and `LIMIT 50` Jaccard scan).
- Upgrade `modules/calendar_reminders.py` with natural-language time parsing, reminder completion/deletion endpoints, and structured error logging.
- Update `modules/vision.py` to support configurable/pluggable vision models.
- Update `ui/index.html` & `ui/app.js` with SRI hashes on CDN scripts, dynamic model display, and UI panels/actions for Reminders, Notion, and Vision Analyze.

**Acceptance Criteria:**
- Chat commands can naturally read files, open URLs, read Notion pages, and schedule reminders at specific times.
- Memory recall retrieves relevant facts/conversations beyond the latest 50 turns without mid-sentence `[:500]` truncation.
- All backend endpoints have corresponding controls or visibility in the Web UI.
