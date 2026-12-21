"""
ARACHNOS — Startup & Environment Diagnostics
Validates Python, core dependencies, DB schema, and security config without exposing secrets.
"""

import importlib
import platform
import shutil
import sys
from typing import Any, Dict

from core.config import settings
from core.memory import MEMORY_DB, USE_POSTGRES, db, run_migrations


def check_dependencies() -> Dict[str, bool]:
    pkgs = {
        "fastapi": False,
        "uvicorn": False,
        "httpx": False,
        "jwt": False,
        "dotenv": False,
        "PIL": False,
        "mss": False,
        "pyautogui": False,
        "speech_recognition": False,
    }
    for name in pkgs:
        try:
            importlib.import_module(name)
            pkgs[name] = True
        except Exception:
            pkgs[name] = False
    return pkgs


def run_diagnostics() -> Dict[str, Any]:
    """Return non-secret startup diagnostics."""
    schema_version = run_migrations(db)
    deps = check_dependencies()
    return {
        "python": sys.version.split()[0],
        "platform": platform.system(),
        "host": settings.HOST,
        "port": settings.PORT,
        "env": settings.SPIDEY_ENV,
        "db_backend": "postgresql" if USE_POSTGRES else "sqlite",
        "db_path": str(MEMORY_DB) if not USE_POSTGRES else "configured",
        "schema_version": schema_version,
        "ffplay_available": bool(shutil.which("ffplay")),
        "dependencies": deps,
        "integrations_configured": {
            "groq": bool(settings.GROQ_API_KEY),
            "elevenlabs": bool(settings.ELEVENLABS_API_KEY),
            "tavily": bool(settings.TAVILY_API_KEY),
            "notion": bool(settings.NOTION_TOKEN),
            "telegram": bool(settings.TELEGRAM_BOT_TOKEN and settings.TELEGRAM_USER_ID),
        },
    }
