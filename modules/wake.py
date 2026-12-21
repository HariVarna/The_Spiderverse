"""
SPIDEY — Wake Word Module (Phase 3)
Listens for "Hey Spidey" using speech recognition
Triggers a request to the local server when detected
"""

import subprocess
import threading
import urllib.request
import json
import sys
import time

from core.config import settings

WAKE_PHRASES = ["hey spidey", "spidey", "hey spider", "spider"]
SERVER_URL = f"http://localhost:{settings.PORT}/api"

def _listen_loop(callback):
    """Continuously listen for wake word using vosk or whisper."""
    try:
        import speech_recognition as sr
        r = sr.Recognizer()
        r.energy_threshold = 300
        r.dynamic_energy_threshold = True
        mic = sr.Microphone()  # ALC257 — card 1

        print("[WAKE] Listening for 'Hey Spidey'...")

        with mic as source:
            r.adjust_for_ambient_noise(source, duration=1)

        while True:
            try:
                with mic as source:
                    audio = r.listen(source, timeout=3, phrase_time_limit=4)
                try:
                    text = r.recognize_google(audio).lower()
                    print(f"[WAKE] Heard: {text}")
                    if any(phrase in text for phrase in WAKE_PHRASES):
                        print("[WAKE] Wake word detected!")
                        callback(text)
                except sr.UnknownValueError:
                    pass
                except sr.RequestError:
                    # Offline fallback — just ping
                    pass
            except Exception:
                time.sleep(0.5)
                continue

    except ImportError:
        print("[WAKE] speech_recognition not installed. Run: pip install SpeechRecognition")
    except Exception as e:
        print(f"[WAKE] Error: {e}")

def _on_wake(heard_text):
    """Called when wake word is detected."""
    # Play feedback chime/voice
    try:
        if sys.platform == "win32":
            import winsound
            winsound.Beep(1000, 200)
        else:
            subprocess.Popen(["espeak-ng", "-v", "en-gb+m3", "-s", "180", "Yeah?"],
                             stderr=subprocess.DEVNULL)
    except Exception:
        pass

    # Send a signal to the server that wake word was triggered
    try:
        payload = json.dumps({"triggered": True, "heard": heard_text}).encode()
        req = urllib.request.Request(
            f"{SERVER_URL}/wake/trigger",
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST"
        )
        urllib.request.urlopen(req, timeout=3)
    except Exception:
        pass

def start_wake_listener():
    """Start wake word listener in background thread."""
    t = threading.Thread(target=_listen_loop, args=(_on_wake,), daemon=True)
    t.start()
    return t
