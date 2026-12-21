"""
ARACHNOS — Vision & Screen Understanding V2
Supports full-screen, partial-screen (region), and multi-monitor capture.
Never fabricates fake screenshots on failure.
"""

import base64
import ctypes
import io
import json
import platform
import urllib.error
import urllib.request
from typing import Any, Dict, List, Optional

from core.config import settings

GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"
IS_WINDOWS = platform.system() == "Windows"


class ScreenCaptureError(RuntimeError):
    """Raised when screen capture cannot be performed."""


def list_monitors() -> List[Dict[str, Any]]:
    """Enumerate available displays without requiring external services."""
    try:
        import mss

        with mss.mss() as sct:
            return [
                {
                    "index": idx,
                    "left": m.get("left", 0),
                    "top": m.get("top", 0),
                    "width": m.get("width", 0),
                    "height": m.get("height", 0),
                }
                for idx, m in enumerate(sct.monitors)
            ]
    except Exception:
        if IS_WINDOWS:
            try:
                user32 = ctypes.windll.user32
                w = user32.GetSystemMetrics(0)
                h = user32.GetSystemMetrics(1)
                if w > 0 and h > 0:
                    return [{"index": 1, "left": 0, "top": 0, "width": w, "height": h}]
            except Exception:
                pass
    return []


def _crop_and_resize_pil(img, region: Optional[Dict[str, int]], max_width: int, max_height: int) -> bytes:
    if region:
        x = max(0, int(region.get("x", 0)))
        y = max(0, int(region.get("y", 0)))
        w = max(1, int(region.get("width", img.width)))
        h = max(1, int(region.get("height", img.height)))
        box = (x, y, min(img.width, x + w), min(img.height, y + h))
        if box[2] <= box[0] or box[3] <= box[1]:
            raise ScreenCaptureError("Invalid capture region outside screen bounds.")
        img = img.crop(box)

    if img.width > max_width or img.height > max_height:
        img.thumbnail((max_width, max_height))

    buffer = io.BytesIO()
    img.convert("RGB").save(buffer, format="JPEG", quality=80)
    return buffer.getvalue()


def capture_screen_bytes(
    monitor: int = 1,
    region: Optional[Dict[str, int]] = None,
    max_width: int = 1280,
    max_height: int = 720,
) -> bytes:
    """
    Capture the active screen or a selected region and return JPEG bytes.
    Raises ScreenCaptureError if capture fails (never returns a fake screenshot).
    """
    errors: List[str] = []

    # Primary: mss (supports multi-monitor + fast region capture)
    try:
        import mss
        from PIL import Image

        with mss.mss() as sct:
            if monitor < 0 or monitor >= len(sct.monitors):
                raise ScreenCaptureError(f"Monitor index {monitor} out of range (0..{len(sct.monitors) - 1}).")
            target = sct.monitors[monitor]
            sct_img = sct.grab(target)
            img = Image.frombytes("RGB", sct_img.size, sct_img.bgra, "raw", "BGRX")
            return _crop_and_resize_pil(img, region, max_width, max_height)
    except ScreenCaptureError:
        raise
    except Exception as e:
        errors.append(f"mss: {e}")

    # Secondary: Pillow ImageGrab (Windows/macOS/X11)
    try:
        from PIL import ImageGrab

        img = ImageGrab.grab(all_screens=(monitor == 0))
        return _crop_and_resize_pil(img, region, max_width, max_height)
    except ScreenCaptureError:
        raise
    except Exception as e:
        errors.append(f"ImageGrab: {e}")

    raise ScreenCaptureError(
        "Screen capture unavailable (headless/locked session or missing Pillow/mss): " + "; ".join(errors)
    )


def capture_screen_base64(
    monitor: int = 1,
    region: Optional[Dict[str, int]] = None,
) -> str:
    """Capture current screen and return JPEG image as base64 string."""
    raw_bytes = capture_screen_bytes(monitor=monitor, region=region)
    return base64.b64encode(raw_bytes).decode("utf-8")


def analyze_screen(
    prompt: str = "What is currently visible on the screen? Describe key details.",
    monitor: int = 1,
    region: Optional[Dict[str, int]] = None,
) -> str:
    """Capture screen and analyze content using configured Groq Vision model."""
    if not settings.GROQ_API_KEY:
        return "[ERROR] GROQ_API_KEY not configured in settings."

    try:
        b64_image = capture_screen_base64(monitor=monitor, region=region)
    except ScreenCaptureError as e:
        return f"[ERROR] {e}"

    try:
        payload = json.dumps({
            "model": settings.VISION_MODEL,
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": prompt},
                        {
                            "type": "image_url",
                            "image_url": {"url": f"data:image/jpeg;base64,{b64_image}"},
                        },
                    ],
                }
            ],
            "max_tokens": 512,
        }).encode()

        req = urllib.request.Request(
            GROQ_URL,
            data=payload,
            headers={
                "Authorization": f"Bearer {settings.GROQ_API_KEY}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=20) as r:
            res = json.loads(r.read().decode("utf-8"))
            return res["choices"][0]["message"]["content"]
    except urllib.error.HTTPError as e:
        err_msg = e.read().decode("utf-8", errors="ignore")
        return f"[ERROR] Vision API ({e.code}) for model '{settings.VISION_MODEL}': {err_msg[:300]}"
    except Exception as e:
        return f"[ERROR] Could not analyze screen: {e}"
