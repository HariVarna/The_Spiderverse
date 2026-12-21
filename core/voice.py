"""
ARACHNOS — Voice Engine V2 (Text-to-Speech Abstraction)
Providers: ElevenLabs (primary), Piper TTS (offline), System SAPI/espeak (fallback).
Supports configurable provider selection, interruptible playback, and mute controls.
"""

import json
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import urllib.error
import urllib.request
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Dict, List, Optional

from core.config import settings

IS_WINDOWS = platform.system() == "Windows"
VOICE_DIR = Path(__file__).parent.parent / "data" / "voice"
PIPER_MODEL = VOICE_DIR / "en_US-ryan-high.onnx"
VOICE_ID = "IKne3meq5aSn9XLyUdCD"

VOICE_MUTED = False
_SPEAK_LOCK = threading.Lock()
_INTERRUPT_EVENT = threading.Event()
_ACTIVE_PLAYER: Optional[subprocess.Popen] = None
_IS_SPEAKING = False


def _clean(text: str) -> str:
    text = re.sub(r"```[\s\S]*?```", " ", text)
    text = re.sub(r"`([^`]*)`", r"\1", text)
    text = re.sub(r"\*\*(.*?)\*\*", r"\1", text)
    text = re.sub(r"\*(.*?)\*", r"\1", text)
    text = re.sub(r"#+\s*", "", text)
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)
    text = re.sub(r"https?://\S+", "", text)
    text = re.sub(r"---+", "", text)
    text = re.sub(r"[\U00010000-\U0010ffff\u2600-\u27bf\ufe0f]", "", text)
    text = re.sub(r"\n+", ". ", text)
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def _terminate_active_player() -> None:
    global _ACTIVE_PLAYER
    if _ACTIVE_PLAYER and _ACTIVE_PLAYER.poll() is None:
        try:
            _ACTIVE_PLAYER.terminate()
        except Exception:
            pass
    _ACTIVE_PLAYER = None


def _play_audio_process(cmd: List[str], stdin_data: Optional[str] = None) -> None:
    global _ACTIVE_PLAYER
    _terminate_active_player()
    if _INTERRUPT_EVENT.is_set():
        return
    _ACTIVE_PLAYER = subprocess.Popen(
        cmd,
        stdin=subprocess.PIPE if stdin_data is not None else None,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        text=stdin_data is not None,
    )
    if stdin_data is not None:
        _ACTIVE_PLAYER.communicate(input=stdin_data, timeout=30)
    else:
        _ACTIVE_PLAYER.wait()


def stop_speaking() -> None:
    """Interrupt any ongoing speech playback immediately."""
    global _IS_SPEAKING
    _INTERRUPT_EVENT.set()
    _terminate_active_player()
    if IS_WINDOWS:
        try:
            import winsound
            winsound.PlaySound(None, winsound.SND_PURGE)
        except Exception:
            pass
    _IS_SPEAKING = False


def set_muted(muted: bool) -> None:
    global VOICE_MUTED
    VOICE_MUTED = bool(muted)
    if VOICE_MUTED:
        stop_speaking()


def get_voice_status() -> Dict[str, object]:
    return {
        "muted": VOICE_MUTED,
        "speaking": _IS_SPEAKING,
        "provider": settings.VOICE_PROVIDER,
        "elevenlabs_configured": bool(settings.ELEVENLABS_API_KEY),
        "piper_available": PIPER_MODEL.exists(),
    }


class TTSProvider(ABC):
    name: str

    @abstractmethod
    def is_available(self) -> bool:
        ...

    @abstractmethod
    def synthesize_and_play(self, text: str) -> bool:
        ...


class ElevenLabsTTS(TTSProvider):
    name = "elevenlabs"

    def is_available(self) -> bool:
        return bool(settings.ELEVENLABS_API_KEY)

    def synthesize_and_play(self, text: str) -> bool:
        api_key = settings.ELEVENLABS_API_KEY
        if not api_key or _INTERRUPT_EVENT.is_set():
            return False
        try:
            payload = json.dumps({
                "text": text,
                "model_id": "eleven_multilingual_v2",
                "voice_settings": {
                    "stability": 0.35,
                    "similarity_boost": 0.80,
                    "style": 0.45,
                    "use_speaker_boost": True,
                },
            }).encode()
            req = urllib.request.Request(
                f"https://api.elevenlabs.io/v1/text-to-speech/{VOICE_ID}",
                data=payload,
                headers={
                    "xi-api-key": api_key,
                    "Content-Type": "application/json",
                    "Accept": "audio/mpeg",
                },
            )
            with urllib.request.urlopen(req, timeout=10) as response:
                audio_data = response.read()

            if _INTERRUPT_EVENT.is_set():
                return True

            tmp_file = Path(tempfile.gettempdir()) / "spidey_speech.mp3"
            tmp_file.write_bytes(audio_data)

            if shutil.which("ffplay"):
                _play_audio_process(["ffplay", "-nodisp", "-autoexit", "-loglevel", "quiet", str(tmp_file)])
                return True

            if IS_WINDOWS:
                _play_audio_process([
                    "powershell", "-NoProfile", "-Command",
                    f"$wm = New-Object -ComObject WMPlayer.OCX; $m = $wm.newMedia('{tmp_file}'); "
                    f"$wm.currentPlaylist.appendItem($m); $wm.controls.play(); "
                    f"Start-Sleep -Milliseconds 500; while ($wm.playState -eq 3) {{ Start-Sleep -Milliseconds 200 }}"
                ])
                return True

            for player in ["mpg123", "mpv", "mplayer"]:
                if shutil.which(player):
                    _play_audio_process([player, "-q", str(tmp_file)])
                    return True
            return False
        except urllib.error.HTTPError as e:
            err = e.read().decode("utf-8", errors="ignore")
            print(f"[VOICE] ElevenLabs HTTP {e.code}: {err[:200]}")
            return False
        except Exception as e:
            print(f"[VOICE] ElevenLabs error: {e}")
            return False


class PiperTTS(TTSProvider):
    name = "piper"

    def is_available(self) -> bool:
        return PIPER_MODEL.exists()

    def synthesize_and_play(self, text: str) -> bool:
        if not PIPER_MODEL.exists() or _INTERRUPT_EVENT.is_set():
            return False
        try:
            wav_file = Path(tempfile.gettempdir()) / "spidey_piper.wav"
            piper = subprocess.Popen(
                [
                    sys.executable, "-m", "piper",
                    "--model", str(PIPER_MODEL),
                    "--output_file", str(wav_file),
                    "--length-scale", "1.1",
                    "--noise-scale", "0.8",
                    "--noise-w", "0.9",
                ],
                stdin=subprocess.PIPE,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            piper.communicate(input=text.encode(), timeout=10)
            if _INTERRUPT_EVENT.is_set():
                return True
            if wav_file.exists():
                if shutil.which("aplay"):
                    _play_audio_process(["aplay", "-q", str(wav_file)])
                elif IS_WINDOWS:
                    import winsound
                    winsound.PlaySound(str(wav_file), winsound.SND_FILENAME | winsound.SND_ASYNC)
                return True
            return False
        except Exception:
            return False


class SystemTTS(TTSProvider):
    name = "system"

    def is_available(self) -> bool:
        return IS_WINDOWS or bool(shutil.which("espeak-ng") or shutil.which("espeak"))

    def synthesize_and_play(self, text: str) -> bool:
        if _INTERRUPT_EVENT.is_set():
            return True
        if shutil.which("espeak-ng") or shutil.which("espeak"):
            cmd = "espeak-ng" if shutil.which("espeak-ng") else "espeak"
            try:
                _play_audio_process([cmd, "-v", "en-gb+m3", "-s", "155", text])
                return True
            except Exception:
                pass
        if IS_WINDOWS:
            try:
                ps_script = (
                    "Add-Type -AssemblyName System.Speech; "
                    "$txt = [Console]::In.ReadToEnd(); "
                    "$synth = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
                    "$synth.Speak($txt)"
                )
                _play_audio_process(["powershell", "-NoProfile", "-Command", ps_script], stdin_data=text)
                return True
            except Exception:
                pass
        return False


_PROVIDERS: Dict[str, TTSProvider] = {
    "elevenlabs": ElevenLabsTTS(),
    "piper": PiperTTS(),
    "system": SystemTTS(),
}


def _select_provider_chain(preferred: Optional[str] = None) -> List[TTSProvider]:
    choice = (preferred or settings.VOICE_PROVIDER or "auto").lower()
    if choice in _PROVIDERS and choice != "auto":
        others = [p for k, p in _PROVIDERS.items() if k != choice]
        return [_PROVIDERS[choice]] + others
    return [_PROVIDERS["elevenlabs"], _PROVIDERS["piper"], _PROVIDERS["system"]]


def speak(text: str, provider: Optional[str] = None) -> None:
    if VOICE_MUTED:
        return
    clean = _clean(text)
    if not clean:
        return
    if len(clean) > 400:
        clean = clean[:400] + "."

    # Interrupt any currently playing utterance before starting the new one
    stop_speaking()

    def _run():
        global _IS_SPEAKING
        with _SPEAK_LOCK:
            _INTERRUPT_EVENT.clear()
            _IS_SPEAKING = True
            try:
                for p in _select_provider_chain(provider):
                    if _INTERRUPT_EVENT.is_set():
                        break
                    if p.synthesize_and_play(clean):
                        break
            finally:
                _IS_SPEAKING = False

    threading.Thread(target=_run, daemon=True).start()
