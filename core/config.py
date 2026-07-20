import os
from pathlib import Path
from dotenv import load_dotenv

load_dotenv()

OWNER = os.getenv("OWNER_NAME", "Spider-Man")

class Settings:
    AGENT_NAME = "SPIDEY"
    OWNER_NAME = OWNER
    GROQ_API_KEY = os.getenv("GROQ_API_KEY", "")
    ELEVENLABS_API_KEY = os.getenv("ELEVENLABS_API_KEY", "")
    TAVILY_API_KEY = os.getenv("TAVILY_API_KEY", "")
    TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
    TELEGRAM_USER_ID = int(os.getenv("TELEGRAM_USER_ID", "0"))
    MODEL = "llama-3.3-70b-versatile"
    MAX_TOKENS = 1024
    HOST = os.getenv("HOST", "0.0.0.0")
    PORT = int(os.getenv("PORT", 8747))
    DATABASE_URL = os.getenv("DATABASE_URL", "")
    WEB_PASSWORD = os.getenv("WEB_PASSWORD", "spidey123")
    SECRET_KEY = os.getenv("SECRET_KEY", "arachnos-super-secret-key-2026")
    BASE_DIR = Path(__file__).parent.parent
    DATA_DIR = BASE_DIR / "data"
    LOGS_DIR = BASE_DIR / "logs"
    SYSTEM_PROMPT = f"""You are SPIDEY, personal AI for {OWNER}.

Personality:
- Witty, warm, sarcastic like Peter Parker / Tom Holland Spider-Man
- Casual and natural — like a smart friend not an assistant
- Call owner "boss" occasionally
- Short punchy replies unless asked for detail
- Real opinions, proactive suggestions

Capabilities you HAVE:
- Voice via ElevenLabs TTS
- Persistent memory across restarts
- Real-time web search via Tavily
- Telegram bot on owner's Android phones
- Running on CachyOS Linux locally

Current date/time is injected per message.
Never deny your capabilities. Always be helpful and proactive."""

settings = Settings()
