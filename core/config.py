import os
import secrets
from pathlib import Path
from dotenv import load_dotenv

load_dotenv()

_INSECURE_DEFAULT_PASSWORDS = {"", "spidey123", "password", "admin", "123456"}
_INSECURE_DEFAULT_SECRETS = {"", "arachnos-super-secret-key-2026", "secret", "changeme"}
_LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1"}


def _safe_int(key: str, default: int) -> int:
    """Parse an integer env var, returning default if unset or invalid."""
    val = os.getenv(key, "").strip()
    try:
        return int(val)
    except ValueError:
        return default


def _parse_csv(key: str, default: list[str]) -> list[str]:
    raw = os.getenv(key, "").strip()
    if not raw:
        return default
    return [item.strip() for item in raw.split(",") if item.strip()]


def _load_or_create_secret(file_path: Path, generator) -> str:
    """Load a persisted generated secret or create one with restrictive permissions."""
    file_path.parent.mkdir(parents=True, exist_ok=True)
    if file_path.exists():
        val = file_path.read_text(encoding="utf-8").strip()
        if val:
            return val
    val = generator()
    file_path.write_text(val + "\n", encoding="utf-8")
    try:
        os.chmod(file_path, 0o600)
    except OSError:
        pass
    return val


OWNER = os.getenv("OWNER_NAME", "Spider-Man")


class Settings:
    AGENT_NAME = "SPIDEY"
    OWNER_NAME = OWNER
    GROQ_API_KEY = os.getenv("GROQ_API_KEY", "").strip()
    ELEVENLABS_API_KEY = os.getenv("ELEVENLABS_API_KEY", "").strip()
    TAVILY_API_KEY = os.getenv("TAVILY_API_KEY", "").strip()
    NOTION_TOKEN = os.getenv("NOTION_TOKEN", "").strip()
    TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    TELEGRAM_USER_ID = _safe_int("TELEGRAM_USER_ID", 0)
    MODEL = os.getenv("GROQ_MODEL", "openai/gpt-oss-120b")
    VISION_MODEL = os.getenv("GROQ_VISION_MODEL", "llama-3.2-11b-vision-preview")
    VOICE_PROVIDER = os.getenv("VOICE_PROVIDER", "auto").strip().lower()
    MAX_TOKENS = 1024

    PORT = _safe_int("PORT", 8747)
    MAX_REQUEST_BYTES = _safe_int("MAX_REQUEST_BYTES", 1_048_576)
    SESSION_TTL_SECONDS = _safe_int("SESSION_TTL_SECONDS", 86400)

    BASE_DIR = Path(__file__).parent.parent
    DATA_DIR = BASE_DIR / "data"
    LOGS_DIR = BASE_DIR / "logs"

    DATABASE_URL = os.getenv("DATABASE_URL", "").strip()

    def __init__(self):
        self.SPIDEY_ENV = os.getenv("SPIDEY_ENV", "development").strip().lower()
        # Network security: default to localhost; LAN requires explicit HOST=0.0.0.0
        self.HOST = os.getenv("HOST", "127.0.0.1").strip() or "127.0.0.1"
        self.CORS_ORIGINS = _parse_csv(
            "CORS_ORIGINS",
            [f"http://127.0.0.1:{self.PORT}", f"http://localhost:{self.PORT}"],
        )
        self.ALLOWED_HOSTS = _parse_csv(
            "ALLOWED_HOSTS",
            ["127.0.0.1", "localhost", "testserver"],
        )
        if self.HOST not in _LOCAL_HOSTS and self.HOST not in self.ALLOWED_HOSTS:
            self.ALLOWED_HOSTS.append(self.HOST)

        env_secret = os.getenv("SECRET_KEY", "").strip()
        if env_secret and env_secret not in _INSECURE_DEFAULT_SECRETS:
            self.SECRET_KEY = env_secret
        elif self.SPIDEY_ENV == "production":
            self.SECRET_KEY = ""
        else:
            self.SECRET_KEY = _load_or_create_secret(
                self.DATA_DIR / ".secret_key",
                lambda: secrets.token_hex(32),
            )

        env_pass = os.getenv("WEB_PASSWORD", "").strip()
        if env_pass and env_pass.lower() not in _INSECURE_DEFAULT_PASSWORDS:
            self.WEB_PASSWORD = env_pass
        elif self.SPIDEY_ENV == "production" or self.HOST not in _LOCAL_HOSTS:
            self.WEB_PASSWORD = ""
        else:
            pw_file = self.DATA_DIR / ".web_password"
            existed = pw_file.exists()
            self.WEB_PASSWORD = _load_or_create_secret(
                pw_file,
                lambda: secrets.token_urlsafe(16),
            )
            if not existed:
                print(f"[SECURITY] Generated local WEB_PASSWORD in {pw_file}")

    def validate_security_config(self) -> None:
        """Fail closed if required security credentials are missing in LAN or production mode."""
        is_lan = self.HOST not in _LOCAL_HOSTS
        is_prod = self.SPIDEY_ENV == "production"

        if not self.SECRET_KEY or self.SECRET_KEY in _INSECURE_DEFAULT_SECRETS:
            raise RuntimeError(
                "SECRET_KEY must be explicitly configured with a strong random value."
            )
        if not self.WEB_PASSWORD or self.WEB_PASSWORD.lower() in _INSECURE_DEFAULT_PASSWORDS:
            mode = "production" if is_prod else "LAN (non-localhost)" if is_lan else "local"
            raise RuntimeError(
                f"WEB_PASSWORD must be explicitly configured (and non-default) in {mode} mode."
            )
        if "*" in self.CORS_ORIGINS:
            raise RuntimeError("Wildcard '*' is not allowed in CORS_ORIGINS.")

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

Current date/time is injected per message.
Never deny your capabilities. Always be helpful and proactive."""

    def update_env_and_settings(self, updates: dict):
        """Update runtime settings, environment variables, and persist to .env file."""
        if "WEB_PASSWORD" in updates:
            new_pw = str(updates["WEB_PASSWORD"]).strip()
            if not new_pw or new_pw.lower() in _INSECURE_DEFAULT_PASSWORDS:
                raise ValueError("WEB_PASSWORD cannot be empty or a predictable default.")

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
                if key in ("TELEGRAM_USER_ID", "PORT", "SESSION_TTL_SECONDS", "MAX_REQUEST_BYTES"):
                    try:
                        setattr(self, key, int(val))
                    except ValueError:
                        pass
                else:
                    setattr(self, key, str(val))

        if "OWNER_NAME" in updates:
            self.OWNER_NAME = str(updates["OWNER_NAME"])


settings = Settings()
