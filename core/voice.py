"""
SPIDEY — Voice System
Primary: ElevenLabs (emotional, human-like)
Fallback: Piper TTS (offline)
"""

import subprocess
import threading
import re
import os
import urllib.request
import urllib.error
import json
from pathlib import Path
from dotenv import load_dotenv

load_dotenv()

VOICE_DIR = Path(__file__).parent.parent / "data" / "voice"
PIPER_MODEL = VOICE_DIR / "en_US-ryan-high.onnx"
ELEVENLABS_API_KEY = os.getenv("ELEVENLABS_API_KEY", "")

# Charlie — young, warm, slightly sarcastic. Closest free ElevenLabs voice to Peter Parker
VOICE_ID = "IKne3meq5aSn9XLyUdCD"

def _clean(text: str) -> str:
    text = re.sub(r'\*\*.*?\*\*', '', text)
    text = re.sub(r'\*.*?\*', '', text)
    text = re.sub(r'`.*?`', '', text)
    text = re.sub(r'#+\s', '', text)
    text = re.sub(r'\[.*?\]\(.*?\)', '', text)
    text = re.sub(r'---+', '', text)
    text = re.sub(r'\n+', '. ', text)
    text = re.sub(r'\s+', ' ', text)
    return text.strip()

def _speak_elevenlabs(text: str) -> bool:
    """Speak using ElevenLabs API — emotional human voice."""
    if not ELEVENLABS_API_KEY:
        return False
    try:
        payload = json.dumps({
            "text": text,
            "model_id": "eleven_turbo_v2",
            "voice_settings": {
                "stability": 0.4,         # lower = more expressive/emotional
                "similarity_boost": 0.75, # how close to original voice
                "style": 0.35,            # style exaggeration — adds personality
                "use_speaker_boost": True
            }
        }).encode()

        req = urllib.request.Request(
            f"https://api.elevenlabs.io/v1/text-to-speech/{VOICE_ID}",
            data=payload,
            headers={
                "xi-api-key": ELEVENLABS_API_KEY,
                "Content-Type": "application/json",
                "Accept": "audio/mpeg"
            }
        )
        with urllib.request.urlopen(req, timeout=10) as response:
            audio_data = response.read()

        # Play via ffplay (silent) or aplay
        ffplay = subprocess.run(
            ["which", "ffplay"], capture_output=True
        ).returncode == 0

        if ffplay:
            proc = subprocess.Popen(
                ["ffplay", "-nodisp", "-autoexit", "-loglevel", "quiet", "-"],
                stdin=subprocess.PIPE
            )
            proc.stdin.write(audio_data)
            proc.stdin.close()
            proc.wait()
        else:
            # fallback: save to tmp and play with mpg123 or aplay
            tmp = Path("/tmp/spidey_speech.mp3")
            tmp.write_bytes(audio_data)
            for player in ["mpg123", "mpv", "mplayer"]:
                if subprocess.run(["which", player], capture_output=True).returncode == 0:
                    subprocess.run([player, "-q", str(tmp)], check=False)
                    break
        return True

    except urllib.error.URLError:
        return False  # offline — fall back to piper
    except Exception:
        return False

def _speak_piper(text: str) -> bool:
    """Fallback: Piper TTS — natural but flat."""
    try:
        piper = subprocess.Popen(
            ["python", "-m", "piper",
             "--model", str(PIPER_MODEL),
             "--output-raw",
             "--length-scale", "1.1",
             "--noise-scale", "0.8",
             "--noise-w", "0.9",
            ],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL
        )
        aplay = subprocess.Popen(
            ["aplay", "-r", "22050", "-f", "S16_LE", "-t", "raw", "-"],
            stdin=piper.stdout,
            stderr=subprocess.DEVNULL
        )
        piper.stdin.write(text.encode())
        piper.stdin.close()
        piper.stdout.close()
        aplay.wait()
        return True
    except Exception:
        return False

def _speak_espeak(text: str):
    """Last resort fallback."""
    try:
        subprocess.run([
            "espeak-ng", "-v", "en-gb+m3",
            "-s", "155", "-p", "55", "-a", "180",
            text
        ], check=False, stderr=subprocess.DEVNULL)
    except FileNotFoundError:
        pass

VOICE_MUTED = False

def speak(text: str):
    if VOICE_MUTED:
        return
    clean = _clean(text)
    if not clean:
        return
    if len(clean) > 400:
        clean = clean[:400] + "."

    def _run():
        if not _speak_elevenlabs(clean):
            if not _speak_piper(clean):
                _speak_espeak(clean)

    threading.Thread(target=_run, daemon=True).start()
