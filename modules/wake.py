"""
ARACHNOS — Voice Engine V2 (Wake Word & Speech-to-Text Abstraction)
Provides STT provider abstraction, runtime capability detection,
transcript deduplication, and interruption of ongoing TTS.
"""

import json
import subprocess
import sys
import threading
import time
import urllib.request
from abc import ABC, abstractmethod
from typing import Any, Dict, Optional

from core.config import settings
from core.voice import stop_speaking

WAKE_PHRASES = ["hey spidey", "spidey", "hey spider", "spider"]
SERVER_URL = f"http://localhost:{settings.PORT}/api"

_STATE: Dict[str, Any] = {
    "listening": False,
    "processing": False,
    "available": False,
    "reason": "Not started",
    "last_heard": "",
    "last_trigger": None,
}
_LAST_TRANSCRIPT = ""
_LAST_TRANSCRIPT_TIME = 0.0
_DEDUP_WINDOW_SECONDS = 3.0


class STTProvider(ABC):
    name: str

    @abstractmethod
    def is_available(self) -> bool:
        ...

    @abstractmethod
    def transcribe(self, recognizer, audio) -> Optional[str]:
        ...


class GoogleSTT(STTProvider):
    name = "google_stt"

    def is_available(self) -> bool:
        try:
            import speech_recognition  # noqa: F401
            return True
        except ImportError:
            return False

    def transcribe(self, recognizer, audio) -> Optional[str]:
        import speech_recognition as sr
        try:
            return recognizer.recognize_google(audio)
        except (sr.UnknownValueError, sr.RequestError):
            return None


def detect_stt_capabilities() -> Dict[str, Any]:
    has_sr = False
    has_pyaudio = False
    try:
        import speech_recognition  # noqa: F401
        has_sr = True
    except ImportError:
        pass
    try:
        import pyaudio  # noqa: F401
        has_pyaudio = True
    except ImportError:
        pass
    return {
        "speech_recognition": has_sr,
        "pyaudio": has_pyaudio,
        "ready": has_sr and has_pyaudio,
    }


def get_wake_status() -> Dict[str, Any]:
    return dict(_STATE)


def is_duplicate_transcript(text: str, now: Optional[float] = None) -> bool:
    """Prevent duplicate execution when STT repeats the same utterance within 3 seconds."""
    global _LAST_TRANSCRIPT, _LAST_TRANSCRIPT_TIME
    t = now if now is not None else time.time()
    norm = " ".join(text.lower().strip().split())
    if not norm:
        return True
    if norm == _LAST_TRANSCRIPT and (t - _LAST_TRANSCRIPT_TIME) < _DEDUP_WINDOW_SECONDS:
        return True
    _LAST_TRANSCRIPT = norm
    _LAST_TRANSCRIPT_TIME = t
    return False


def _listen_loop(callback, stt: Optional[STTProvider] = None):
    caps = detect_stt_capabilities()
    if not caps["ready"]:
        _STATE["available"] = False
        _STATE["listening"] = False
        _STATE["reason"] = "Missing SpeechRecognition or PyAudio"
        print(f"[WAKE] Unavailable: {_STATE['reason']}")
        return

    try:
        import speech_recognition as sr

        provider = stt or GoogleSTT()
        r = sr.Recognizer()
        r.energy_threshold = 300
        r.dynamic_energy_threshold = True
        mic = sr.Microphone()

        _STATE["available"] = True
        _STATE["listening"] = True
        _STATE["reason"] = "Listening"
        print("[WAKE] Listening for 'Hey Spidey'...")

        with mic as source:
            r.adjust_for_ambient_noise(source, duration=1)

        while True:
            try:
                with mic as source:
                    audio = r.listen(source, timeout=3, phrase_time_limit=4)
                _STATE["processing"] = True
                text = provider.transcribe(r, audio)
                _STATE["processing"] = False
                if not text:
                    continue
                lower = text.lower()
                _STATE["last_heard"] = lower
                if any(phrase in lower for phrase in WAKE_PHRASES):
                    if not is_duplicate_transcript(lower):
                        callback(lower)
            except Exception:
                _STATE["processing"] = False
                time.sleep(0.5)
    except Exception as e:
        _STATE["available"] = False
        _STATE["listening"] = False
        _STATE["reason"] = str(e)
        print(f"[WAKE] Error: {e}")


def _on_wake(heard_text: str):
    """Interrupt ongoing speech and notify wake handler."""
    stop_speaking()
    _STATE["last_trigger"] = time.strftime("%Y-%m-%dT%H:%M:%S")

    try:
        if sys.platform == "win32":
            import winsound
            winsound.Beep(1000, 150)
        else:
            subprocess.Popen(["espeak-ng", "-v", "en-gb+m3", "-s", "180", "Yeah?"], stderr=subprocess.DEVNULL)
    except Exception:
        pass


def start_wake_listener():
    """Start wake word listener in background thread."""
    t = threading.Thread(target=_listen_loop, args=(_on_wake,), daemon=True)
    t.start()
    return t
