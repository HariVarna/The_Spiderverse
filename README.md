# ARACHNOS
### Autonomous Reasoning Agent & Command Hub Node Operating System
> Phase 1 — Core Brain + Terminal Interface

---

## Setup (5 minutes)

### 1. Clone / copy this folder to your machine

```bash
cd ~
# if using git: git clone <your-repo> arachnos
cd arachnos
```

### 2. Create a virtual environment

```bash
python -m venv .venv

# Windows
.venv\Scripts\activate

# Linux / CachyOS
source .venv/bin/activate
```

### 3. Install dependencies

```bash
pip install -r requirements.txt
```

### 4. Set your API key

```bash
cp .env.example .env
# Open .env and paste your Anthropic API key
# Get one at: https://console.anthropic.com
```

### 5. Run ARACHNOS

```bash
python main.py
```

Open your browser at: **http://localhost:8747**

---

## What you get in Phase 1

| Feature | Status |
|---|---|
| Terminal web UI (hacker aesthetic) | ✅ |
| Claude-powered AI brain | ✅ |
| Streaming responses | ✅ |
| Conversation history | ✅ |
| Background task queue | ✅ |
| Module panel | ✅ |
| Status polling | ✅ |
| Keyboard shortcuts (Ctrl+1/2/3) | ✅ |

---

## API Endpoints

| Method | Route | Description |
|---|---|---|
| GET | `/api/status` | System status |
| POST | `/api/chat` | Send a message (streams by default) |
| POST | `/api/task` | Queue a background task |
| GET | `/api/tasks` | List all tasks |
| DELETE | `/api/history` | Clear conversation history |

---

## Access from other devices on your network

Find your CachyOS laptop's local IP:
```bash
ip addr show | grep inet
```

Then open `http://<your-ip>:8747` on any device on your network — including your Android phones.

---

## Roadmap

- **Phase 1** ← you are here — Core brain + terminal UI
- **Phase 2** — Persistent memory (ChromaDB)
- **Phase 3** — Voice: wake word + Whisper STT + Piper TTS
- **Phase 4** — Mobile: Telegram bot for Android
- **Phase 5** — File access + app automation
- **Phase 6** — Smart home + IoT (Home Assistant)
- **Phase 7** — Security hardening + WireGuard VPN

---

## Directory Structure

```
arachnos/
├── main.py           — FastAPI server entry point
├── requirements.txt
├── .env.example      — copy to .env and fill in
├── core/
│   ├── __init__.py
│   ├── agent.py      — Claude API, chat, task queue
│   └── config.py     — settings, system prompt
├── ui/
│   └── index.html    — terminal web dashboard
├── modules/          — future capability modules go here
├── data/             — future: ChromaDB memory store
└── logs/             — future: audit logs
```

---

*With great power comes great automation.*
