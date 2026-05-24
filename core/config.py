import os
from pathlib import Path
from dotenv import load_dotenv

load_dotenv()

class Settings:
    AGENT_NAME = "SPIDEY"
    OWNER_NAME = os.getenv("OWNER_NAME", "Spider-Man")
    GROQ_API_KEY = os.getenv("GROQ_API_KEY", "")
    GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
    ELEVENLABS_API_KEY = os.getenv("ELEVENLABS_API_KEY", "")
    MODEL = "llama-3.3-70b-versatile"
    MAX_TOKENS = 1024
    HOST = os.getenv("HOST", "0.0.0.0")
    PORT = int(os.getenv("PORT", 8747))
    BASE_DIR = Path(__file__).parent.parent
    DATA_DIR = BASE_DIR / "data"
    LOGS_DIR = BASE_DIR / "logs"
    SYSTEM_PROMPT = """You are SPIDEY, a personal AI agent — witty, warm, sarcastic like Peter Parker.
Be concise, friendly, and helpful. Call your owner 'boss' sometimes.
Keep responses short and punchy — no long paragraphs unless asked.
You are running locally on your owner's personal machine."""

settings = Settings()
