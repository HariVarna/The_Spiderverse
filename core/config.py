import os
from pathlib import Path
from dotenv import load_dotenv

load_dotenv()

def _safe_int(key: str, default: int) -> int:
    """Parse an integer env var, returning default if unset or invalid."""
    val = os.getenv(key, "").strip()
    try:
        return int(val)
    except ValueError:
        return default

OWNER = os.getenv("OWNER_NAME", "Spider-Man")

class Settings:
    AGENT_NAME = "SPIDEY"
    OWNER_NAME = OWNER
    GROQ_API_KEY = os.getenv("GROQ_API_KEY", "")
    ELEVENLABS_API_KEY = os.getenv("ELEVENLABS_API_KEY", "")
    TAVILY_API_KEY = os.getenv("TAVILY_API_KEY", "")
    TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
    TELEGRAM_USER_ID = _safe_int("TELEGRAM_USER_ID", 0)
    MODEL = os.getenv("GROQ_MODEL", "openai/gpt-oss-120b")
    MAX_TOKENS = 1024
    HOST = os.getenv("HOST", "0.0.0.0")
    PORT = _safe_int("PORT", 8747)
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

    def update_env_and_settings(self, updates: dict):
        """Update runtime settings, environment variables, and persist to .env file."""
        env_path = self.BASE_DIR / ".env"
        env_lines = []
        if env_path.exists():
            env_lines = env_path.read_text(encoding="utf-8").splitlines()
        
        updated_keys = set()
        new_env_lines = []
        
        for line in env_lines:
            stripped = line.strip()
            if stripped and not stripped.startswith("#") and "=" in stripped:
                key = stripped.split("=", 1)[0].strip()
                if key in updates:
                    val = updates[key]
                    new_env_lines.append(f"{key}={val}")
                    updated_keys.add(key)
                else:
                    new_env_lines.append(line)
            else:
                new_env_lines.append(line)
                
        for key, val in updates.items():
            if key not in updated_keys:
                new_env_lines.append(f"{key}={val}")
                
        env_path.write_text("\n".join(new_env_lines) + "\n", encoding="utf-8")
        
        for key, val in updates.items():
            os.environ[key] = str(val)
            if hasattr(self, key):
                if key == "TELEGRAM_USER_ID" or key == "PORT":
                    try:
                        setattr(self, key, int(val))
                    except ValueError:
                        pass
                else:
                    setattr(self, key, str(val))
                    
        if "OWNER_NAME" in updates:
            self.OWNER_NAME = str(updates["OWNER_NAME"])

settings = Settings()

