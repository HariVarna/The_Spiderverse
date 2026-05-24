"""
SPIDEY — Autonomous Reasoning Agent & Command Hub Node Operating System
Phase 1: Core Brain + CLI Interface
"""

import asyncio
import uvicorn
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse

from core.agent import agent_router
from core.config import settings

app = FastAPI(title="SPIDEY", version="0.1.0", docs_url=None, redoc_url=None)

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
    return {"status": "online", "agent": "SPIDEY", "version": "0.1.0"}

if __name__ == "__main__":
    from core.voice import speak
    speak("Spidey online. All systems ready.")
    uvicorn.run("main:app", host="0.0.0.0", port=8747, reload=True)
