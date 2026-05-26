"""
SPIDEY — App Launcher Module (Phase 5)
Open browser apps and system apps by command
"""

import subprocess
import platform
import os

IS_LINUX = platform.system() == "Linux"
IS_WINDOWS = platform.system() == "Windows"

# ── Browser app URLs ───────────────────────────────────────────────────────────
BROWSER_APPS = {
    "notion": "https://notion.so",
    "gmail": "https://mail.google.com",
    "mail": "https://mail.google.com",
    "spotify": "https://open.spotify.com",
    "music": "https://open.spotify.com",
    "whatsapp": "https://web.whatsapp.com",
    "youtube": "https://youtube.com",
    "github": "https://github.com",
    "calendar": "https://calendar.google.com",
    "drive": "https://drive.google.com",
    "docs": "https://docs.google.com",
    "sheets": "https://sheets.google.com",
    "meet": "https://meet.google.com",
    "twitter": "https://twitter.com",
    "reddit": "https://reddit.com",
    "chatgpt": "https://chat.openai.com",
    "claude": "https://claude.ai",
}

# ── System apps ────────────────────────────────────────────────────────────────
SYSTEM_APPS = {
    "terminal": ["kitty"] if IS_LINUX else ["cmd"],
    "files": ["dolphin"] if IS_LINUX else ["explorer"],
    "vscode": ["code"],
    "cursor": ["cursor"],
    "settings": ["systemsettings"] if IS_LINUX else ["ms-settings:"],
}

def open_app(app_name: str) -> str:
    """Open an app by name — browser or system."""
    name = app_name.lower().strip()

    # Check browser apps first
    for key, url in BROWSER_APPS.items():
        if key in name or name in key:
            try:
                if IS_LINUX:
                    subprocess.Popen(["xdg-open", url], stderr=subprocess.DEVNULL)
                else:
                    os.startfile(url)
                return f"Opening {key.capitalize()} in browser..."
            except Exception as e:
                return f"[ERROR] Could not open {key}: {e}"

    # Check system apps
    for key, cmd in SYSTEM_APPS.items():
        if key in name or name in key:
            try:
                subprocess.Popen(cmd, stderr=subprocess.DEVNULL)
                return f"Opening {key}..."
            except Exception as e:
                return f"[ERROR] Could not open {key}: {e}"

    # Try direct command
    try:
        subprocess.Popen([name], stderr=subprocess.DEVNULL)
        return f"Launching {name}..."
    except Exception:
        return f"[NOT FOUND] Don't know how to open '{app_name}'. Available: {', '.join(list(BROWSER_APPS.keys())[:8])}..."

def open_url(url: str) -> str:
    """Open any URL in the browser."""
    try:
        if not url.startswith("http"):
            url = "https://" + url
        if IS_LINUX:
            subprocess.Popen(["xdg-open", url], stderr=subprocess.DEVNULL)
        else:
            os.startfile(url)
        return f"Opening {url}..."
    except Exception as e:
        return f"[ERROR] {e}"

def set_volume(level: int) -> str:
    """Set system volume (0-100)."""
    level = max(0, min(100, level))
    try:
        if IS_LINUX:
            subprocess.run(["pactl", "set-sink-volume", "@DEFAULT_SINK@", f"{level}%"],
                         check=False, capture_output=True)
        return f"Volume set to {level}%"
    except Exception as e:
        return f"[ERROR] {e}"

def take_screenshot() -> str:
    """Take a screenshot and save to Downloads."""
    from pathlib import Path
    import time
    path = Path.home() / "Downloads" / f"screenshot_{int(time.time())}.png"
    try:
        if IS_LINUX:
            subprocess.run(["scrot", str(path)], check=False, capture_output=True)
            if not path.exists():
                subprocess.run(["import", "-window", "root", str(path)],
                             check=False, capture_output=True)
        return f"Screenshot saved to {path.name}"
    except Exception as e:
        return f"[ERROR] {e}"

def get_available_apps() -> str:
    """List all apps Spidey can open."""
    browser = ", ".join(BROWSER_APPS.keys())
    system = ", ".join(SYSTEM_APPS.keys())
    return f"Browser apps: {browser}\nSystem apps: {system}"
