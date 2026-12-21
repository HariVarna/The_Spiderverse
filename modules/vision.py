"""
SPIDEY — Vision & Screen Perception Module
Captures screen and uses Groq Vision API (llama-3.2-11b-vision-preview) to analyze screen contents.
"""

import base64
import tempfile
import json
import urllib.request
import urllib.error
from pathlib import Path
from core.config import settings

GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"
VISION_MODEL = "llama-3.2-11b-vision-preview"

def capture_screen_bytes() -> bytes:
    """Capture screen and return JPEG bytes directly."""
    try:
        from PIL import ImageGrab
        import io
        img = ImageGrab.grab()
        img.thumbnail((1280, 720))
        buffer = io.BytesIO()
        img.save(buffer, format="JPEG", quality=80)
        return buffer.getvalue()
    except Exception:
        try:
            import mss
            import io
            from PIL import Image
            with mss.mss() as sct:
                monitor = sct.monitors[1]
                sct_img = sct.grab(monitor)
                img = Image.frombytes("RGB", sct_img.size, sct_img.bgra, "raw", "BGRX")
                img.thumbnail((1280, 720))
                buffer = io.BytesIO()
                img.save(buffer, format="JPEG", quality=80)
                return buffer.getvalue()
        except Exception:
            try:
                from PIL import Image, ImageDraw
                import io
                img = Image.new("RGB", (640, 360), color=(10, 11, 16))
                d = ImageDraw.Draw(img)
                d.text((20, 20), "SPIDEY VISION — Screen session locked or headless", fill=(231, 76, 60))
                buffer = io.BytesIO()
                img.save(buffer, format="JPEG")
                return buffer.getvalue()
            except Exception:
                # Minimal 1x1 JPEG bytes if Pillow is not installed
                return (
                    b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00"
                    b"\xff\xdb\x00C\x00\x08\x06\x06\x07\x06\x05\x08\x07\x07\x07\t\t\x08\n\x0c"
                    b"\x14\r\x0c\x0b\x0b\x0c\x19\x12\x13\x0f\x14\x1d\x1a\x1f\x1e\x1d\x1a\x1c"
                    b"\x1c $.' \",#\x1c\x1c(7),01444\x1f'9=82<.342\xff\xc0\x00\x0b\x08\x00\x01"
                    b"\x00\x01\x01\x01\x11\x00\xff\xc4\x00\x1f\x00\x00\x01\x05\x01\x01\x01\x01"
                    b"\x01\x01\x00\x00\x00\x00\x00\x00\x00\x00\x01\x02\x03\x04\x05\x06\x07\x08"
                    b"\t\n\x0b\xff\xda\x00\x08\x01\x01\x00\x00?\x00\xfb\xd4\xff\xd9"
                )

def capture_screen_base64() -> str:
    """Capture current screen and return JPEG image as base64 string."""
    raw_bytes = capture_screen_bytes()
    return base64.b64encode(raw_bytes).decode("utf-8")

def analyze_screen(prompt: str = "What is currently visible on the screen? Describe key details.") -> str:
    """Capture screen and analyze content using Groq Vision model."""
    if not settings.GROQ_API_KEY:
        return "[ERROR] GROQ_API_KEY not configured in settings."

    try:
        b64_image = capture_screen_base64()
        payload = json.dumps({
            "model": VISION_MODEL,
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": prompt},
                        {
                            "type": "image_url",
                            "image_url": {
                                "url": f"data:image/jpeg;base64,{b64_image}"
                            }
                        }
                    ]
                }
            ],
            "max_tokens": 512
        }).encode()

        req = urllib.request.Request(
            GROQ_URL,
            data=payload,
            headers={
                "Authorization": f"Bearer {settings.GROQ_API_KEY}",
                "Content-Type": "application/json"
            },
            method="POST"
        )
        with urllib.request.urlopen(req, timeout=15) as r:
            res = json.loads(r.read().decode("utf-8"))
            return res["choices"][0]["message"]["content"]
    except urllib.error.HTTPError as e:
        err_msg = e.read().decode("utf-8")
        return f"[ERROR] Vision API request failed: {e.code} — {err_msg}"
    except Exception as e:
        return f"[ERROR] Could not analyze screen: {e}"
