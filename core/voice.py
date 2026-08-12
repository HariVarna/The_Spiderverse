"""
SPIDEY — Voice System
Primary: ElevenLabs (emotional, human-like)
Fallback: Piper TTS (offline)
"""

import subprocess
import threading
import re
import os
import shutil
import tempfile
import platform
import urllib.request
import urllib.error
import json
from pathlib import Path
from dotenv import load_dotenv

load_dotenv()

IS_WINDOWS = platform.system() == "Windows"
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

        tmp_dir = Path(tempfile.gettempdir())
        tmp_file = tmp_dir / "spidey_speech.mp3"
        tmp_file.write_bytes(audio_data)

        if shutil.which("ffplay"):
            subprocess.run(
                ["ffplay", "-nodisp", "-autoexit", "-loglevel", "quiet", str(tmp_file)],
                stderr=subprocess.DEVNULL
            )
            return True

        if IS_WINDOWS:
            ps_cmd = f"(New-Object Media.MediaPlayer).Open('{tmp_file}'); (New-Object Media.MediaPlayer).Play()"
            # Use PowerShell WMP player via Start-Process or wmplayer
            res = subprocess.run(["powershell", "-c", f"$wm = New-Object -ComObject WMPlayer.OCX; $m = $wm.newMedia('{tmp_file}'); $wm.currentPlaylist.appendItem($m); $wm.controls.play(); Start-Sleep -s 3"], capture_output=True)
            return True
        else:
            for player in ["mpg123", "mpv", "mplayer"]:
                if shutil.which(player):
                    subprocess.run([player, "-q", str(tmp_file)], check=False)
                    return True
        return True

    except Exception:
        return False

def _speak_piper(text: str) -> bool:
    """Fallback: Piper TTS — natural but flat."""
    if not PIPER_MODEL.exists():
        return False
    try:
        tmp_dir = Path(tempfile.gettempdir())
        wav_file = tmp_dir / "spidey_piper.wav"
        
        piper = subprocess.Popen(
            ["python", "-m", "piper",
             "--model", str(PIPER_MODEL),
             "--output_file", str(wav_file),
             "--length-scale", "1.1",
             "--noise-scale", "0.8",
             "--noise-w", "0.9",
            ],
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL
        )
        piper.communicate(input=text.encode(), timeout=10)

        if wav_file.exists():
            if shutil.which("aplay"):
                subprocess.run(["aplay", "-q", str(wav_file)], stderr=subprocess.DEVNULL)
            elif IS_WINDOWS:
                import winsound
                winsound.PlaySound(str(wav_file), winsound.SND_FILENAME | winsound.SND_ASYNC)
            return True
        return False
    except Exception:
        return False

def _speak_espeak(text: str):
    """Last resort fallback: espeak or Windows SAPI."""
    if shutil.which("espeak-ng") or shutil.which("espeak"):
        cmd = "espeak-ng" if shutil.which("espeak-ng") else "espeak"
        try:
            subprocess.run([cmd, "-v", "en-gb+m3", "-s", "155", text], check=False, stderr=subprocess.DEVNULL)
            return
        except Exception:
            pass

    if IS_WINDOWS:
        try:
            safe_text = text.replace("'", "''")
            ps_script = f"Add-Type -AssemblyName System.Speech; $synth = New-Object System.Speech.Synthesis.SpeechSynthesizer; $synth.Speak('{safe_text}')"
            subprocess.run(["powershell", "-Command", ps_script], stderr=subprocess.DEVNULL)
        except Exception:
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

