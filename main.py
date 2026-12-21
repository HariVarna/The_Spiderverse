"""
SPIDEY — Main Server (Security-Hardened, Lifespan Managed)
"""

from contextlib import asynccontextmanager
import os
os.environ["PYTHONWARNINGS"] = "ignore"
import uvicorn
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse, JSONResponse

from core.agent import agent_router
from core.config import settings
from core.diagnostics import run_diagnostics
from core.logging_config import logger
from core.voice import stop_speaking

# Validate security configuration on import/startup (fail closed in LAN/prod mode)
settings.validate_security_config()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    diag = run_diagnostics()
    logger.info(
        "ARACHNOS starting on %s:%s (%s, db=%s v%s)",
        diag["host"],
        diag["port"],
        diag["platform"],
        diag["db_backend"],
        diag["schema_version"],
    )
    yield
    stop_speaking()
    logger.info("ARACHNOS shutdown complete.")


app = FastAPI(
    title="SPIDEY",
    version="4.2.0",
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
    lifespan=lifespan,
)

app.add_middleware(
    TrustedHostMiddleware,
    allowed_hosts=settings.ALLOWED_HOSTS,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ORIGINS,
    allow_credentials=False,
    allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type"],
)


@app.middleware("http")
async def limit_request_size(request: Request, call_next):
    content_length = request.headers.get("content-length")
    if content_length:
        try:
            if int(content_length) > settings.MAX_REQUEST_BYTES:
                return JSONResponse(
                    status_code=413,
                    content={"detail": "Request payload too large"},
                )
        except ValueError:
            return JSONResponse(
                status_code=400,
                content={"detail": "Invalid Content-Length header"},
            )
    return await call_next(request)


app.include_router(agent_router, prefix="/api")
app.mount("/static", StaticFiles(directory="ui"), name="static")


# Public endpoint: Serves the SPA shell (no secrets)
@app.get("/")
async def root():
    return FileResponse("ui/index.html")


# Public endpoint: Minimal liveness probe (no internal metrics or secrets)
@app.get("/health")
async def health():
    return {"status": "online", "agent": "SPIDEY"}


if __name__ == "__main__":
    from core.voice import speak

    # Start wake word listener
    try:
        from modules.wake import start_wake_listener
        start_wake_listener()
        logger.info("Wake word listener initialized")
    except Exception as e:
        logger.warning("Wake word unavailable: %s", e)

    # Start Telegram bot
    try:
        from modules.telegram_bot import start_telegram_bot
        start_telegram_bot()
    except Exception as e:
        logger.warning("Telegram bot unavailable: %s", e)

    # Start Reminder scheduler
    try:
        from modules.calendar_reminders import start_reminder_scheduler
        start_reminder_scheduler()
        logger.info("Reminder scheduler active")
    except Exception as e:
        logger.warning("Reminder scheduler error: %s", e)

    speak("Spidey online. Security systems active. All systems go, boss.")
    uvicorn.run("main:app", host=settings.HOST, port=settings.PORT, reload=False)
