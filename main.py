"""
SPIDEY — Main Server (Phase 4)
"""

import os
os.environ["PYTHONWARNINGS"] = "ignore"
import uvicorn
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse

from core.agent import agent_router
from core.config import settings

app = FastAPI(title="SPIDEY", version="4.0.0", docs_url=None, redoc_url=None)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(agent_router, prefix="/api")
app.mount("/static", StaticFiles(directory="ui"), name="static")

@app.get("/")
async def root():
    return FileResponse("ui/index.html")

@app.get("/health")
async def health():
    return {"status": "online", "agent": "SPIDEY", "version": "4.0.0"}

if __name__ == "__main__":
    from core.voice import speak

    # Start wake word listener
    try:
        from modules.wake import start_wake_listener
        start_wake_listener()
        print("[SPIDEY] Wake word listener active")
    except Exception as e:
        print(f"[SPIDEY] Wake word unavailable: {e}")

    # Start Telegram bot
    try:
        from modules.telegram_bot import start_telegram_bot
        start_telegram_bot()
    except Exception as e:
        print(f"[SPIDEY] Telegram bot unavailable: {e}")

    # Start Reminder scheduler
    try:
        from modules.calendar_reminders import start_reminder_scheduler
        start_reminder_scheduler()
        print("[SPIDEY] Reminder scheduler active")
    except Exception as e:
        print(f"[SPIDEY] Reminder scheduler error: {e}")

    speak("Spidey online. Vision, auto-typing, and smart reminders active. All systems go, boss.")
    uvicorn.run("main:app", host=settings.HOST, port=settings.PORT, reload=False)
