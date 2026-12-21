# ARACHNOS / SPIDEY — Deep Repository Audit Report

**Audit Date:** 2026-12-21  
**Scope:** Full repository inspection (`main.py`, `core/`, `modules/`, `ui/`, `requirements.txt`, `.env.example`, `Dockerfile`, `render.yaml`, `README.md`, `TODO`)  
**Methodology:** Static code inspection of every file, endpoint, dependency, and integration; verification of README claims against actual implementation; runtime dependency and API behavior checks observed during repository inspection.

---

## Executive Summary

ARACHNOS / SPIDEY is a functional single-user FastAPI personal assistant prototype with a terminal-style web UI, SQLite/PostgreSQL persistence, Groq LLM streaming, ElevenLabs/Piper/SAPI TTS, Tavily search, Telegram polling, and local OS helpers.

However, the codebase has accumulated significant **architectural debt**, **unauthenticated sensitive endpoints**, **unlisted optional dependencies**, **dead/duplicated code**, **hardcoded Linux/model assumptions**, and **silent failure paths** that must be resolved before V2 expansion.

### Summary by Severity
| Severity | Count | Highlights |
|---|---|---|
| **Critical** | 2 | Unauthenticated `/api/vision/screenshot` exposing live desktop; default hardcoded `WEB_PASSWORD` (`spidey123`) & `SECRET_KEY` |
| **High** | 7 | Stored XSS in Web UI; blocking sync HTTP calls in async routes; missing/deprecated vision model & unpinned/missing deps in `requirements.txt`; Telegram Markdown parse failures & auth guard edge case; dead/duplicate code in `modules/apps.py`; missing `GET /api/history` |
| **Medium** | 9 | In-memory-only `conversation_history` shared across all clients; naive memory truncation (`[:500]`) & `LIMIT 50` Jaccard recall; per-query DB connections; unvalidated `folder` arg in `search_files`; hardcoded Linux prompt; `.env.example` missing auth/DB/model vars |
| **Low** | 5 | Unused `groq` package in `requirements.txt`; no SRI hashes on UI CDN scripts; hardcoded `Llama-3.3` labels in HTML; bare `except` in reminder loop; unused module functions |

---

## Feature Verification Matrix (README vs. Reality)

| Advertised Feature | Status | Evidence & Notes |
|---|---|---|
| FastAPI + Terminal Web UI | **Works** | `main.py`, `ui/index.html`, `ui/app.js`, `ui/style.css` |
| Groq Streaming Chat | **Works (with caveats)** | `core/agent.py` streams via `httpx`. `llama-3.3-70b-versatile` was unavailable on the tested Groq account (updated to `openai/gpt-oss-120b` via `GROQ_MODEL`). |
| Persistent SQLite / Postgres Memory | **Partial** | `core/memory.py` persists conversations, facts, profile, tasks, and reminders, but `conversation_history` in `core/agent.py` is in-memory only and resets on restart. |
| ElevenLabs TTS + Piper Fallback | **Works (with caveats)** | `core/voice.py` works when `ELEVENLABS_API_KEY` has `text_to_speech` permission and `ffplay` is installed; Piper requires manual download of `en_US-ryan-high.onnx` into `data/voice/`. |
| Wake Word (`Hey Spidey`) | **Incomplete / Degraded** | `modules/wake.py` requires `SpeechRecognition` + `PyAudio` (neither in `requirements.txt`), uses Google cloud STT, and `/api/wake/trigger` only appends a greeting without capturing a follow-up command. |
| Tavily Web Search | **Works** | `modules/search.py` works when `TAVILY_API_KEY` is set; keyword-based `should_search()` has false positives/negatives. |
| Telegram Bot | **Works (with caveats)** | `modules/telegram_bot.py` polls Telegram API, but legacy `parse_mode="Markdown"` fails on unbalanced LLM markdown characters (`_`, `*`, `[`). |
| File Access (`modules/files.py`) | **Partial** | `search_files` and `list_folder` work; `read_file` and `open_file` are imported in `core/agent.py` but never wired into `_detect_action` or endpoints. |
| App Launcher & Media Control | **Partial / Buggy** | `modules/apps.py` works for `BROWSER_APPS`, `SYSTEM_APPS`, and Windows/Linux media keys, but contains 46 lines of unreachable duplicate code (lines 185–231). |
| Notion Integration | **Partial** | `search_notion` and `list_databases` work; `get_page_content()` is implemented in `modules/notion_api.py` but never wired to an endpoint or action. |
| Vision / Screen Perception | **Broken on Groq** | `capture_screen_bytes()` works if `Pillow`/`mss` are installed (not in `requirements.txt`), but `VISION_MODEL = "llama-3.2-11b-vision-preview"` is deprecated/unavailable on Groq. |
| Smart Reminders | **Partial** | `modules/calendar_reminders.py` schedules and triggers reminders, but voice/chat `"remind me to ..."` hardcodes `now + 1 hour` and ignores actual time phrases. |
| `GET /api/history` (README) | **Missing** | Documented in `README.md`, but only `DELETE /api/history` exists in `core/agent.py`. |

---

## Detailed Findings by Category

### 1. Backend Architecture & Code Quality

#### F-01: Unreachable Duplicate Code in `modules/apps.py`
- **Location:** `modules/apps.py` (`get_available_apps`, lines 180–231)
- **Current Implementation:** `get_available_apps()` returns a `dict` on line 180, followed immediately by 47 lines of indented/unindented duplicate logic (`name = app_name.lower().strip()`, a second `open_url()`, and a second `get_available_apps()`).
- **Actual Problem:** Dead code and shadowed function definitions (`open_url`, `get_available_apps`).
- **Severity:** **High**
- **Potential Impact:** Confusing maintenance; if `get_available_apps()` is edited above, the second definition shadows it with a `str` return type instead of `dict`.
- **Recommended Solution:** Remove the dead/duplicate block (lines 185–231) and unify OS-aware launching in one clean helper.
- **Affected Modules:** `modules/apps.py`, `core/agent.py`.

#### F-02: Monolithic Router & Global Mutable State in `core/agent.py`
- **Location:** `core/agent.py` (lines 36–42, 214–508)
- **Current Implementation:** `conversation_history`, `task_queue`, `completed_tasks`, `_start_time`, and `wake_last_trigger` are module-level globals mutated without locks across async FastAPI handlers.
- **Actual Problem:** All business logic, intent parsing, HTTP routing, LLM client calls, and state management live in one 500+ line file. Multi-client usage (e.g., Web UI + Telegram simultaneously) interleaves messages in the same `conversation_history`.
- **Severity:** **Medium**
- **Potential Impact:** Race conditions under concurrent requests, cross-channel context pollution, and difficulty testing.
- **Recommended Solution:** Extract `LLMService`, `IntentRouter`, `TaskService`, and `SessionManager` (keyed by session/channel ID) with `asyncio.Lock` protection.
- **Affected Modules:** `core/agent.py`, `modules/telegram_bot.py`.

#### F-03: Stale `SYSTEM_PROMPT` & Missing `NOTION_TOKEN` in `Settings`
- **Location:** `core/config.py` (`Settings`, lines 15–96)
- **Current Implementation:** `SYSTEM_PROMPT` is built once at class definition time using `OWNER` and hardcodes `"Running on CachyOS Linux locally"`. `NOTION_TOKEN` is absent from `Settings` and `SettingsUpdateRequest`.
- **Actual Problem:** Updating `OWNER_NAME` via `/api/settings` updates `self.OWNER_NAME` but never rebuilds `SYSTEM_PROMPT`. `NOTION_TOKEN` cannot be viewed or updated from the Settings UI.
- **Severity:** **Low**
- **Potential Impact:** Incorrect OS/owner context in LLM prompts; Notion token requires manual `.env` editing.
- **Recommended Solution:** Convert `SYSTEM_PROMPT` to a dynamic `@property` or builder function using `platform.system()` and `self.OWNER_NAME`; add `NOTION_TOKEN` to `Settings` and `SettingsUpdateRequest`.
- **Affected Modules:** `core/config.py`, `core/agent.py`, `modules/notion_api.py`.

---

### 2. AI Inference & Conversation Handling

#### F-04: Orphaned User Messages on LLM Failure
- **Location:** `core/agent.py` (`chat`, line 243; `_stream`, lines 285–318)
- **Current Implementation:** `conversation_history.append({"role": "user", "content": req.message})` runs before the Groq API call.
- **Actual Problem:** If Groq returns 401/404/429 or times out, the failed user message remains in `conversation_history` without a matching assistant response.
- **Severity:** **Medium**
- **Potential Impact:** Pollutes future prompt context with unanswered turns.
- **Recommended Solution:** Append both user and assistant messages together only after a successful response (or roll back on failure).
- **Affected Modules:** `core/agent.py`.

#### F-05: Fragile Regex Intent Routing & Unwired Tools
- **Location:** `core/agent.py` (`_detect_action`, lines 115–192)
- **Current Implementation:** Hardcoded substring/regex matching (`"open"`, `"play"`, `"remind me to"`, etc.).
- **Actual Problem:**
  - False positives: `"play"` + `"music"` in a normal question (`"what is a good play about music?"`) triggers `play_song()`.
  - `"remind me to ..."` ignores any date/time in the message and hardcodes `datetime.now() + timedelta(hours=1)`.
  - `read_file`, `open_file`, `open_url`, `press_hotkey`, and `get_page_content` are never reachable via chat.
- **Severity:** **Medium**
- **Potential Impact:** Unintended browser/app launches and broken reminder scheduling.
- **Recommended Solution:** Replace regex heuristics with structured LLM function/tool calling (Groq tool-use API) with explicit schemas and confirmation for side-effecting actions.
- **Affected Modules:** `core/agent.py`, `modules/apps.py`, `modules/files.py`, `modules/calendar_reminders.py`, `modules/automation.py`, `modules/notion_api.py`.

#### F-06: Deprecated Groq Vision Model
- **Location:** `modules/vision.py` (`VISION_MODEL`, line 15)
- **Current Implementation:** `VISION_MODEL = "llama-3.2-11b-vision-preview"`
- **Actual Problem:** Model is deprecated on Groq and absent from `/v1/models` on the active account.
- **Severity:** **High**
- **Potential Impact:** `analyze_screen()` and `/api/vision/analyze` fail with `404 model_not_found`.
- **Recommended Solution:** Make `VISION_MODEL` configurable via `GROQ_VISION_MODEL` env var and support pluggable vision providers (e.g., Groq vision when available, OpenAI/Gemini/local Ollama `llava` fallback).
- **Affected Modules:** `modules/vision.py`, `core/config.py`.

---

### 3. Memory Retrieval, Storage & Persistence

#### F-07: Truncated Memory Context & Naive Similarity Search
- **Location:** `core/agent.py` (`_build_messages`, line 199) & `core/memory.py` (`recall_relevant`, lines 177–183; `recall_facts`, lines 197–206)
- **Current Implementation:** `_build_messages` slices `memory_ctx[:500]`. `recall_relevant` scans only the latest 50 rows using unweighted Jaccard token overlap; `recall_facts` loads the entire `facts` table into Python.
- **Actual Problem:** Memory context is arbitrarily cut off at 500 characters, older conversations (>50 turns ago) are completely unreachable, and Jaccard overlap treats stopwords (`the`, `is`, `a`) equally with key nouns.
- **Severity:** **Medium**
- **Potential Impact:** Poor long-term recall and degraded response personalization as history grows.
- **Recommended Solution:** Use SQLite FTS5 / Postgres `tsvector` (or lightweight local embeddings) with token-budgeted formatting instead of `[:500]` character slicing.
- **Affected Modules:** `core/memory.py`, `core/agent.py`.

#### F-08: Per-Query Database Connections & No SQLite WAL Mode
- **Location:** `core/memory.py` (`DBConnection`, lines 38–85)
- **Current Implementation:** Every `execute()`, `fetchall()`, and `fetchone()` opens a new `sqlite3.connect()` or `psycopg2.connect()` and closes it immediately.
- **Actual Problem:** High latency for PostgreSQL (TCP/TLS handshake per query) and `database is locked` risk under concurrent SQLite writes (chat + reminder loop + background tasks).
- **Severity:** **Medium**
- **Potential Impact:** Slow responses on cloud Postgres and potential SQLite lock errors.
- **Recommended Solution:** Enable SQLite `PRAGMA journal_mode=WAL; PRAGMA busy_timeout=5000;` and use `psycopg2.pool.ThreadedConnectionPool` (or SQLAlchemy/asyncpg) for PostgreSQL.
- **Affected Modules:** `core/memory.py`, `modules/calendar_reminders.py`.

---

### 4. Authentication, Authorization & API Security
*(See `SECURITY_AUDIT.md` for full vulnerability breakdown, CVSS-style impact, and remediation.)*
- **Confirmed Critical:** Unauthenticated `GET /api/vision/screenshot` (`core/agent.py:348`); default `WEB_PASSWORD="spidey123"` & `SECRET_KEY="arachnos-super-secret-key-2026"` (`core/config.py:29-30`).
- **Confirmed High:** Unauthenticated state-mutating endpoints (`/api/history` DELETE, `/api/voice/mute`, `/api/voice/unmute`, `/api/wake/trigger`, `/api/tasks`, `/api/status`); Stored XSS in `ui/app.js`; Telegram `ALLOWED_ID == 0` guard logic; JWT accepted in URL query param (`?access_token=`).

---

### 5. Screen Capture & Computer Automation

#### F-09: Unlisted Dependencies & SendKeys Escaping Bug
- **Location:** `modules/vision.py` (`PIL`, `mss`), `modules/automation.py` (`pyautogui`, `SendKeys` line 22)
- **Current Implementation:** `Pillow`, `mss`, and `pyautogui` are not in `requirements.txt`. Windows `SendKeys` fallback only escapes `'`, `{`, `}`.
- **Actual Problem:** Fresh installs lack `Pillow`/`mss`/`pyautogui`. On Windows, `type_text("100% + (test)")` triggers `SendKeys` modifier keys (`+` = Shift, `^` = Ctrl, `%` = Alt, `(` `)` = grouping).
- **Severity:** **Medium**
- **Potential Impact:** Corrupted keystrokes or unintended shortcuts when typing special characters.
- **Recommended Solution:** Document/group optional desktop dependencies (`requirements-desktop.txt` or extras) and escape all `SendKeys` special characters (`+`, `^`, `%`, `~`, `(`, `)`, `[`, `]`, `{`, `}`) or use clipboard-paste / `ctypes` `SendInput`.
- **Affected Modules:** `modules/automation.py`, `modules/vision.py`, `requirements.txt`.

---

### 6. Voice Recognition & Speech Generation

#### F-10: Wake Word Missing Dependencies & Incomplete Flow
- **Location:** `modules/wake.py` (`_listen_loop`, `_on_wake`)
- **Current Implementation:** Imports `speech_recognition` (not in `requirements.txt`), calls Google STT (`r.recognize_google`), and triggers `/api/wake/trigger` which only appends a static greeting.
- **Actual Problem:** Does not work out of the box without manual `SpeechRecognition` + `PyAudio` install; sends microphone audio to Google servers; doesn't record or forward the user's actual spoken command after the wake word.
- **Severity:** **Medium**
- **Potential Impact:** Advertised hands-free voice command loop is non-functional end-to-end.
- **Recommended Solution:** Add offline wake-word/STT option (e.g., `faster-whisper` or `vosk` / `openwakeword`) and capture the follow-up utterance to route to `/api/chat`.
- **Affected Modules:** `modules/wake.py`, `core/agent.py`.

#### F-11: Piper & Windows WMP Fallback Limitations
- **Location:** `core/voice.py` (`_speak_elevenlabs` line 84, `_speak_piper` lines 97–126)
- **Current Implementation:** Without `ffplay`, Windows ElevenLabs playback uses `WMPlayer.OCX` with a hardcoded `Start-Sleep -s 3`. Piper requires `data/voice/en_US-ryan-high.onnx` (not included).
- **Actual Problem:** Speech longer than 3 seconds is cut off if `ffplay` is absent; Piper silently returns `False` without guiding the user on model setup.
- **Severity:** **Low**
- **Potential Impact:** Truncated audio on Windows machines without `ffplay`.
- **Recommended Solution:** Use `pygame`/`sounddevice` or poll WMP `playState` instead of fixed `Start-Sleep -s 3`, and add a CLI/startup helper to download Piper models on demand.
- **Affected Modules:** `core/voice.py`.

---

### 7. Telegram Integration

#### F-12: Legacy Markdown Parse Failures & Blocking Polling
- **Location:** `modules/telegram_bot.py` (`_send` line 103, `_poll_loop` line 175)
- **Current Implementation:** `_send` always sends `"parse_mode": "Markdown"`. `_poll_loop` uses blocking `urllib.request` and spawns a new `threading.Thread` per message.
- **Actual Problem:** LLM replies containing unmatched `_`, `*`, or `[` cause Telegram's API to reject the message with `400 Bad Request: can't parse entities`, silently dropping the response.
- **Severity:** **High**
- **Potential Impact:** Users receive no reply on Telegram whenever Spidey outputs code or snake_case identifiers.
- **Recommended Solution:** Retry without `parse_mode` if Markdown parsing fails (or escape MarkdownV2 properly); convert polling to async `httpx` or `python-telegram-bot` with bounded worker concurrency.
- **Affected Modules:** `modules/telegram_bot.py`.

---

### 8. File Access & Application Launching

#### F-13: Unchecked `folder` Argument in `search_files` & Restrictive MIME Filter
- **Location:** `modules/files.py` (`search_files` line 27, `read_file` line 99)
- **Current Implementation:** `search_files(query, folder=None)` skips `_is_allowed()` when `folder` is provided. `read_file()` rejects any file whose guessed MIME type doesn't start with `"text"` (e.g., `.json`, `.js`, `.xml`).
- **Actual Problem:** Direct callers passing `folder` bypass the whitelist; valid text-based config/code files like `.json` are rejected as non-text.
- **Severity:** **Medium**
- **Potential Impact:** Whitelist bypass if `folder` is ever exposed; inability to read JSON/JS files.
- **Recommended Solution:** Enforce `_is_allowed(Path(folder))` in `search_files()` and allow known text MIME types (`application/json`, `application/javascript`, `application/xml`, etc.).
- **Affected Modules:** `modules/files.py`.

---

### 9. Frontend Rendering & Interaction

#### F-14: Missing History Reload, Missing Module UIs, & Stale Labels
- **Location:** `ui/index.html` (lines 48, 206), `ui/app.js`
- **Current Implementation:** HTML hardcodes `Llama-3.3` / `Llama-3.3-70B` until `/api/status` loads. No UI panels/controls exist for Reminders, Notion, or Vision Analyze; no initial fetch of past conversations on page load (since `GET /api/history` is missing).
- **Severity:** **Medium**
- **Potential Impact:** Refreshing the browser loses visible chat context; several backend features are invisible in the UI.
- **Recommended Solution:** Implement `GET /api/history`, load recent messages on startup, add Reminders/Vision/Notion widgets, and sanitize all rendered HTML with DOMPurify.
- **Affected Modules:** `ui/index.html`, `ui/app.js`, `core/agent.py`.

---

### 10. Cross-Platform, Performance, Error Handling, Dependencies, Deployment & Missing Features

- **Cross-Platform (`F-15`, Medium):** `core/config.py` hardcodes `"CachyOS Linux"`; `modules/apps.py` volume control on Windows sends 50+ keystrokes; `Dockerfile` lacks audio/screen-capture system packages (`ffmpeg`, `espeak-ng`, `portaudio`).
- **Performance (`F-16`, High):** `analyze_screen()`, `search_notion()`, and `list_databases()` use synchronous `urllib.request` directly inside `async def` FastAPI routes, blocking the entire event loop during network I/O.
- **Error Handling (`F-17`, Low):** `modules/calendar_reminders.py` uses bare `except Exception: pass` in `_reminder_loop()`, hiding DB or TTS failures.
- **Dependencies (`F-18`, High):** `groq==0.11.0` in `requirements.txt` is unused; `Pillow`, `mss`, `pyautogui`, `SpeechRecognition`, `pyaudio` are used in `modules/` but absent from `requirements.txt`; `ui/index.html` loads `marked` and `highlight.js` from CDNs without SRI hashes.
- **Deployment (`F-19`, Medium):** `.env.example` omits `WEB_PASSWORD`, `SECRET_KEY`, `DATABASE_URL`, `GROQ_MODEL`. `render.yaml` deploys desktop-only modules (`wake`, `vision`, `automation`, `files`, `apps`) into a headless cloud container.
- **Missing Functionality (`F-20`, High):** `GET /api/history` (documented in `README.md`), reminder deletion/completion, natural-language reminder time parsing, and `notion_api.get_page_content` endpoint.
