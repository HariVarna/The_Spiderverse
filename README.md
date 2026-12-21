# ARACHNOS / SPIDEY V2
### Autonomous Reasoning Agent & Command Hub Node Operating System

> **Local-first personal AI assistant built on FastAPI, Groq, SQLite/PostgreSQL, and a vanilla OS dashboard.**

---

## 1. Installation & First-Time Setup

### Core Installation (Windows & Linux)

```bash
git clone https://github.com/HariVarna/The_Spiderverse.git
cd The_Spiderverse
python -m venv .venv
```

Activate the virtual environment:
- **Windows (PowerShell):** `.venv\Scripts\activate`
- **Linux / macOS:** `source .venv/bin/activate`

Install core dependencies:
```bash
pip install -r requirements.txt
```

Optional desktop capabilities (screen capture, GUI hotkeys, wake-word microphone):
```bash
pip install -r requirements-desktop.txt
```

Development & test dependencies:
```bash
pip install -r requirements-dev.txt
```

---

## 2. Configuration

Copy `.env.example` to `.env` (never commit `.env` or overwrite an existing `.env`):
```bash
cp .env.example .env
```

Key settings in `.env`:
- `GROQ_API_KEY`: Required for LLM inference (`gsk_...`).
- `GROQ_MODEL`: Chat model ID (default `openai/gpt-oss-120b`).
- `GROQ_VISION_MODEL`: Vision model ID (default `llama-3.2-11b-vision-preview`).
- `HOST` / `PORT`: Defaults to `127.0.0.1:8747` (localhost-only).
- `WEB_PASSWORD` & `SECRET_KEY`:
  - On `127.0.0.1` (`development`), if omitted, secure random values are auto-generated in `data/.web_password` and `data/.secret_key`.
  - In LAN (`HOST=0.0.0.0`) or `SPIDEY_ENV=production`, `WEB_PASSWORD` and `SECRET_KEY` **must** be explicitly set or startup fails closed.
- Optional integrations: `ELEVENLABS_API_KEY`, `TAVILY_API_KEY`, `NOTION_TOKEN`, `TELEGRAM_BOT_TOKEN`, `TELEGRAM_USER_ID`, `DATABASE_URL`.

Run the server:
```bash
python main.py
```
Open **http://127.0.0.1:8747** in your browser.

---

## 3. Feature & Capability Matrix

| Feature | Status | Notes |
|---|---|---|
| FastAPI + V2 Dashboard (7 workspaces) | **Implemented** | Overview, Terminal, Memory, Automation, Tasks, Integrations, Settings |
| PyJWT Auth, Logout & Brute-Force Protection | **Implemented** | All `/api/*` routes protected except `/health`, `/api/auth/login`, `/api/auth/config` |
| Groq LLM Provider + Streaming + Retries | **Implemented** | `core/llm.py` with normalized errors and structured tool-calling |
| Isolated Persistent Sessions | **Implemented** | `core/sessions.py` keyed by `session_id` and `owner` |
| Memory Engine V2 (SQLite WAL / Postgres) | **Implemented** | Versioned migrations, weighted relevance, dedup, CRUD (`/api/memory/*`) |
| Safe Tool Registry & Task Cancellation | **Implemented** | Pydantic validation, permission levels, dedup, `/api/tasks/{id}/cancel` |
| Consent-Gated Screen Presentation | **Partial** | Full/region consent + Blob preview implemented; requires `Pillow`/`mss` (`requirements-desktop.txt`) |
| Computer Interaction & Automation | **Partial** | Windows & Linux adapters with confirmation gating; `press_hotkey` on Windows requires `pyautogui`; Linux requires `xdotool`/`wmctrl` |
| Voice TTS (ElevenLabs / Piper / System) | **Implemented** | Interruptible playback, mute, and fallback; ElevenLabs requires `text_to_speech` key permission |
| Wake Word (`Hey Spidey`) | **Partial** | Requires `SpeechRecognition` + `PyAudio`; uses Google STT when enabled |
| Telegram Bot | **Implemented** | Fail-closed `TELEGRAM_USER_ID` check, JWT auth to local API |
| Tavily Web Search & Notion | **Implemented** | Configured via `.env` or Settings workspace |
| Home Assistant / WireGuard / Skill Learning | **Planned** | Not yet implemented |

---

## 4. API Reference

### Public Endpoints
- `GET /` — Dashboard SPA
- `GET /health` — Minimal liveness check
- `GET /api/auth/config` — Returns `{"requires_auth": true}`
- `POST /api/auth/login` — Rate-limited login returning JWT

### Authenticated Endpoints (`Authorization: Bearer <token>`)
- **Auth:** `POST /api/auth/logout`, `GET /api/auth/check`
- **Chat & Sessions:** `POST /api/chat`, `GET /api/history`, `DELETE /api/history`, `GET /api/sessions`, `POST /api/sessions`, `DELETE /api/sessions/{id}`
- **Memory:** `GET /api/memory/facts`, `POST /api/memory/fact`, `PUT /api/memory/fact/{id}`, `DELETE /api/memory/fact/{id}`, `GET /api/memory/search`, `GET /api/memory/categories`, `GET/POST /api/memory/profile`, `GET /api/memory/stats`
- **Tasks & Tools:** `POST /api/task`, `GET /api/tasks`, `POST /api/tasks/{id}/cancel`, `GET /api/tools`, `POST /api/tools/execute`
- **Vision & Automation:** `POST /api/vision/consent`, `GET /api/vision/monitors`, `GET /api/vision/screenshot`, `POST /api/vision/analyze`, `GET /api/automation/capabilities`, `POST /api/automation/execute`, `GET /api/automation/log`, `POST /api/automation/cancel`, `POST /api/automation/type`
- **Voice & Wake:** `GET /api/voice/status`, `POST /api/voice/mute`, `POST /api/voice/unmute`, `POST /api/voice/stop`, `GET /api/wake/status`, `POST /api/wake/trigger`
- **Files, Apps, Notion, Reminders, Integrations, Settings:** `/api/files/*`, `/api/apps/*`, `/api/notion/*`, `/api/reminders/*`, `/api/integrations/status`, `/api/status`, `GET/POST /api/settings`

---

## 5. Testing & Troubleshooting

Run the full automated test suite (no paid keys required):
```bash
pytest -v tests/
```

**Common Issues:**
- *Startup fails with `WEB_PASSWORD must be explicitly configured`*: Your `.env` has `HOST=0.0.0.0` without `WEB_PASSWORD`. Set `HOST=127.0.0.1` for local use or set a strong `WEB_PASSWORD`.
- *Groq 404 `model_not_found`*: Set `GROQ_MODEL` in `.env` to a model enabled on your Groq account (e.g. `openai/gpt-oss-120b`).
- *ElevenLabs 401 `missing_permissions`*: Enable `text_to_speech` on your ElevenLabs API key.
- *503 on `/api/vision/screenshot`*: Install `pip install -r requirements-desktop.txt` (`Pillow`, `mss`).
