"""
SPIDEY — Main Server (Phase 3)
"""

import uvicorn
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse

from core.agent import agent_router
from core.config import settings

app = FastAPI(title="SPIDEY", version="3.0.0", docs_url=None, redoc_url=None)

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
    return {"status": "online", "agent": "SPIDEY", "version": "3.0.0"}

if __name__ == "__main__":
    from core.voice import speak
    speak("Spidey online. Web search active. What's the mission, boss?")

    # Start wake word listener if SpeechRecognition available
    try:
        from modules.wake import start_wake_listener
        start_wake_listener()
        print("[SPIDEY] Wake word listener started — say 'Hey Spidey'")
    except Exception as e:
        print(f"[SPIDEY] Wake word not available: {e}")

    uvicorn.run("main:app", host=settings.HOST, port=settings.PORT, reload=False)
