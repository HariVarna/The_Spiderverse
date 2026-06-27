# 🕷 ARACHNOS
### Autonomous Reasoning Agent & Command Hub Node Operating System

> **Personal AI — Built for one. Runs local. Always on.**
> Codenamed ARACHNOS. Known as **Spidey**.

---

## What is this?

ARACHNOS is a fully local, self-hosted personal AI assistant built on **FastAPI + Groq (llama-3.3-70b)**. It runs on your machine, speaks with your voice, remembers your life, controls your apps, searches the web, reads your files, integrates with Notion — and talks to you on Telegram from anywhere.

No cloud dependency. No subscriptions. No data leaving your machine (except API calls).

---

## Architecture

```
ARACHNOS/
├── main.py                  # FastAPI server + startup orchestration
├── core/
│   ├── agent.py             # Core AI brain — routing, streaming, history
│   ├── config.py            # Settings, env vars, system prompt
│   ├── voice.py             # ElevenLabs TTS (primary) + Piper (offline fallback)
│   └── memory.py            # SQLite persistent memory — conversations, facts, profile
├── modules/
│   ├── wake.py              # Wake word listener — "Hey Spidey"
│   ├── telegram_bot.py      # Telegram bot — mobile access from Android
│   ├── search.py            # Tavily web search with auto-trigger detection
│   ├── files.py             # File access — read, search, open (whitelisted)
│   ├── apps.py              # App launcher, media control, volume
│   └── notion_api.py        # Notion read/search/database listing
├── ui/
│   └── index.html           # Terminal-aesthetic hacker web dashboard
└── data/
    ├── memory.db            # SQLite memory store (auto-created)
    └── voice/               # Piper TTS model files (offline fallback)
```

---

## Setup

### 1. Clone the repo

```bash
git clone https://github.com/HariVarna/The_Spiderverse.git
cd The_Spiderverse
```

### 2. Create a virtual environment

```bash
python -m venv .venv

# Linux / CachyOS
source .venv/bin/activate

# Windows
.venv\Scripts\activate
```

### 3. Install dependencies

```bash
pip install -r requirements.txt
```

### 4. Configure environment

```bash
cp .env.example .env
```

Edit `.env` with your keys:

```env
# Identity
OWNER_NAME=YourName

# LLM — Groq (free tier works great)
GROQ_API_KEY=your_groq_api_key

# Voice — ElevenLabs (optional, falls back to Piper offline)
ELEVENLABS_API_KEY=your_elevenlabs_key

# Web Search — Tavily
TAVILY_API_KEY=your_tavily_key

# Telegram Bot — for mobile access
TELEGRAM_BOT_TOKEN=your_bot_token
TELEGRAM_USER_ID=your_telegram_user_id

# Notion — for page/database access
NOTION_TOKEN=your_notion_integration_token

# Server
HOST=0.0.0.0
PORT=8747
```

### 5. Run Spidey

```bash
python main.py
```

Open your browser at: **http://localhost:8747**

On startup, Spidey will say:
> *"Spidey online. Telegram bot active. All systems go, boss."*

---

## Features — Phase by Phase

### Phase 1 — Core Brain + Terminal UI ✅

| Feature | Details |
|---|---|
| Terminal web dashboard | Hacker aesthetic — dark red/black, monospace |
| AI brain | Groq `llama-3.3-70b-versatile` — fast, free |
| Streaming responses | Real-time token streaming to UI |
| Conversation history | Last 12 turns kept in context |
| Task queue | Background task management |
| Status panel | Uptime, model, queue depth, memory stats |
| Keyboard shortcuts | `Ctrl+1` Chat, `Ctrl+2` Tasks, `Ctrl+3` Memory |
| REST API | `/api/chat`, `/api/task`, `/api/tasks`, `/api/status`, `/api/history` |

---

### Phase 2 — Persistent Memory ✅

| Feature | Details |
|---|---|
| SQLite memory store | `data/memory.db` — survives restarts |
| Conversation memory | All chats stored + recalled by relevance |
| Facts store | Save explicit facts by category |
| Profile store | Key-value personal profile (name, prefs, etc.) |
| Jaccard similarity | Keyword-based recall — no ML deps required |
| Memory API | `/api/memory/facts`, `/api/memory/profile`, `/api/memory/stats` |

---

### Phase 3 — Voice ✅

| Feature | Details |
|---|---|
| ElevenLabs TTS | Primary voice — Charlie (warm, sarcastic, Peter Parker energy) |
| Piper TTS | Offline fallback — `en_US-ryan-high.onnx` |
| Wake word | "Hey Spidey" / "Spidey" via SpeechRecognition |
| Tavily web search | Real-time search auto-triggered by keywords |
| Smart search detection | Triggers on: `news`, `latest`, `weather`, `price`, `who is`, `what happened`, etc. |

---

### Phase 4 — Telegram Bot ✅

| Feature | Details |
|---|---|
| Private Telegram bot | Responds only to your user ID |
| Full AI access | Chat with Spidey from your Android phone |
| `/start` | Wake the bot |
| `/status` | Model, uptime, memory stats, queue |
| `/memory` | View stored facts |
| Long message split | Auto-splits messages over 4000 chars |

---

### Phase 5 — File Access + App Automation + Notion ✅

**File Access (`modules/files.py`)**

| Feature | Details |
|---|---|
| Search files | Search by name across whitelisted folders |
| Open files | `xdg-open` — uses system default app |
| List folder | See contents of Downloads, Documents, Desktop, etc. |
| Read file | Returns text content (up to 2000 chars) |
| Whitelisted folders | `~/Downloads`, `~/Documents`, `~/Desktop`, `~/Pictures`, `~/Music`, `~/Videos` |

**App Launcher + Media Control (`modules/apps.py`)**

| Feature | Details |
|---|---|
| Browser apps | Open `notion`, `gmail`, `youtube`, `spotify`, `github`, `claude`, `calendar`, `drive`, `whatsapp`, `reddit`, `twitter`, `meet` |
| System apps | Launch `kitty`, `dolphin`, `vscode`, `cursor` |
| Media control | Play/pause, next, previous, stop via `playerctl` |
| Now playing | Get current track + artist |
| Volume control | Set system volume via `pactl` |
| Spotify search | Open Spotify search in browser |

**Notion Integration (`modules/notion_api.py`)**

| Feature | Details |
|---|---|
| Search pages | Full-text search across all shared Notion pages |
| Read page | Get block content from any page |
| List databases | See all databases shared with the integration |

---

## Personality

Spidey is configured to be:

- **Witty, warm, sarcastic** — Tom Holland's Peter Parker energy
- **Casual** — like a smart friend, not a corporate assistant
- Calls you **"boss"** occasionally
- Gives **short, punchy replies** unless you ask for detail
- Has **real opinions** and makes proactive suggestions
- Knows it's running on **CachyOS Linux** on your machine

---

## API Reference

| Endpoint | Method | Description |
|---|---|---|
| `/api/chat` | POST | Send a message, get streaming response |
| `/api/task` | POST | Queue a background task |
| `/api/tasks` | GET | List all tasks |
| `/api/status` | GET | System status, uptime, memory stats |
| `/api/history` | GET | Conversation history |
| `/api/memory/facts` | GET | All stored facts |
| `/api/memory/profile` | GET/POST | Owner profile key-values |
| `/api/memory/stats` | GET | Memory database stats |
| `/api/wake/trigger` | POST | Manually trigger wake word event |
| `/health` | GET | Health check |

---

## Tech Stack

| Layer | Tech |
|---|---|
| Server | FastAPI + Uvicorn |
| LLM | Groq — `llama-3.3-70b-versatile` |
| Voice (primary) | ElevenLabs API — Charlie voice |
| Voice (fallback) | Piper TTS (offline) |
| Memory | SQLite (via `sqlite3`) |
| Web Search | Tavily API |
| Telegram | Raw Telegram Bot API (no library) |
| Wake Word | SpeechRecognition + Google STT |
| Media Control | `playerctl` + `pactl` |
| Notion | Notion REST API v1 |
| UI | Vanilla HTML/CSS/JS — terminal aesthetic |
| OS | CachyOS Linux (Arch-based) |

---

## Roadmap

| Phase | Feature | Status |
|---|---|---|
| 1 | Core Brain + Terminal UI | ✅ Done |
| 2 | Persistent Memory (SQLite) | ✅ Done |
| 3 | Voice + Wake Word + Web Search | ✅ Done |
| 4 | Telegram Bot (Mobile Access) | ✅ Done |
| 5 | File Access + App Automation + Notion | ✅ Done |
| 6 | Home Assistant + Smart Reminders + Spotify API | 🔜 Next |
| 7 | Security Hardening + WireGuard VPN | 📋 Planned |
| 8 | Self-improvement + Skill Learning | 💭 Future |

---

## Notes

- The repo is named **The_Spiderverse** — the project is codenamed **ARACHNOS**, the AI is called **Spidey**
- Built for a single owner — all endpoints are private or Telegram-gated by user ID
- No Docker required — runs directly on your CachyOS machine
- Memory, logs, and voice model files live in `data/` — excluded from git via `.gitignore`

---

*"With great power comes great responsibility — and a really good local AI."*
