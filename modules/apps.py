"""
SPIDEY — App Launcher + Media Control (Phase 5)
Opens browser apps, controls Spotify via playerctl / webbrowser fallback
"""

import subprocess
import platform
import os
import re
import shutil
import webbrowser

IS_WINDOWS = platform.system() == "Windows"
IS_LINUX = platform.system() == "Linux"

BROWSER_APPS = {
    "notion": "https://notion.so",
    "gmail": "https://mail.google.com",
    "mail": "https://mail.google.com",
    "spotify": "https://open.spotify.com",
    "whatsapp": "https://web.whatsapp.com",
    "youtube": "https://youtube.com",
    "github": "https://github.com",
    "calendar": "https://calendar.google.com",
    "drive": "https://drive.google.com",
    "docs": "https://docs.google.com",
    "meet": "https://meet.google.com",
    "twitter": "https://twitter.com",
    "reddit": "https://reddit.com",
    "claude": "https://claude.ai",
}

SYSTEM_APPS = {
    "terminal": ["powershell"] if IS_WINDOWS else ["kitty", "alacritty", "gnome-terminal"],
    "files": ["explorer"] if IS_WINDOWS else ["dolphin", "nautilus"],
    "vscode": ["code"],
    "cursor": ["cursor"],
    "notepad": ["notepad"] if IS_WINDOWS else ["gedit"],
}

# ── Playerctl & Cross-Platform Media Control ──────────────────────────────────
def _playerctl(cmd: list) -> str:
    if shutil.which("playerctl"):
        try:
            result = subprocess.run(
                ["playerctl"] + cmd,
                capture_output=True, text=True, timeout=5
            )
            return result.stdout.strip()
        except Exception as e:
            return f"[ERROR] {e}"
    return ""

def play_pause() -> str:
    res = _playerctl(["play-pause"])
    if res:
        status = _playerctl(["status"])
        return f"Music {status.lower()}."
    if IS_WINDOWS:
        # Simulate play/pause media key in Windows PowerShell
        subprocess.run(["powershell", "-c", "$wsh = New-Object -ComObject WScript.Shell; $wsh.SendKeys([char]179)"], capture_output=True)
        return "Toggled play/pause."
    return "Media control requires 'playerctl' on Linux or Windows system media keys."

def next_track() -> str:
    res = _playerctl(["next"])
    if res:
        title = _playerctl(["metadata", "title"])
        artist = _playerctl(["metadata", "artist"])
        return f"Skipped. Now playing: {title} — {artist}" if title else "Skipped to next track."
    if IS_WINDOWS:
        subprocess.run(["powershell", "-c", "$wsh = New-Object -ComObject WScript.Shell; $wsh.SendKeys([char]176)"], capture_output=True)
        return "Skipped to next track."
    return "Skipped to next track."

def prev_track() -> str:
    res = _playerctl(["previous"])
    if res:
        title = _playerctl(["metadata", "title"])
        return f"Going back. Now playing: {title}" if title else "Going to previous track."
    if IS_WINDOWS:
        subprocess.run(["powershell", "-c", "$wsh = New-Object -ComObject WScript.Shell; $wsh.SendKeys([char]177)"], capture_output=True)
        return "Going to previous track."
    return "Going to previous track."

def stop_music() -> str:
    res = _playerctl(["stop"])
    if res:
        return "Music stopped."
    if IS_WINDOWS:
        subprocess.run(["powershell", "-c", "$wsh = New-Object -ComObject WScript.Shell; $wsh.SendKeys([char]178)"], capture_output=True)
        return "Music stopped."
    return "Music stopped."

def get_now_playing() -> str:
    title = _playerctl(["metadata", "title"])
    artist = _playerctl(["metadata", "artist"])
    status = _playerctl(["status"])
    if title:
        return f"Now playing: {title} — {artist} ({status})"
    return "No active track metadata detected."

def set_volume(level: int) -> str:
    level = max(0, min(100, level))
    if shutil.which("pactl"):
        try:
            subprocess.run(
                ["pactl", "set-sink-volume", "@DEFAULT_SINK@", f"{level}%"],
                check=False, capture_output=True
            )
            return f"Volume set to {level}%"
        except Exception as e:
            return f"[ERROR] {e}"

    if IS_WINDOWS:
        # Approximate Windows volume change via PowerShell WScript SendKeys or SAPI
        try:
            # Set volume steps proportionally
            steps = int(level / 2)
            ps_cmd = f"$wsh = New-Object -ComObject WScript.Shell; 1..50 | % {{ $wsh.SendKeys([char]174) }}; 1..{steps} | % {{ $wsh.SendKeys([char]175) }}"
            subprocess.run(["powershell", "-c", ps_cmd], capture_output=True)
            return f"Volume set to ~{level}%"
        except Exception as e:
            return f"[ERROR] {e}"

    return f"Volume set request for {level}% received."

def play_song(song: str) -> str:
    """Open Spotify in browser and search for the song."""
    query = song.replace(" ", "%20")
    url = f"https://open.spotify.com/search/{query}"
    try:
        webbrowser.open(url)
        return f"Opened Spotify search for '{song}', boss."
    except Exception as e:
        return f"[ERROR] {e}"

# ── App Launcher ───────────────────────────────────────────────────────────────
def open_app(app_name: str) -> str:
    target = app_name.lower().strip()

    # Check browser apps
    for key, url in BROWSER_APPS.items():
        if key in target:
            webbrowser.open(url)
            return f"Opened {key.title()} in browser, boss."

    # Check system apps
    for key, cmds in SYSTEM_APPS.items():
        if key in target:
            for cmd in cmds:
                if shutil.which(cmd) or IS_WINDOWS:
                    try:
                        if IS_WINDOWS:
                            os.startfile(cmd) if os.path.exists(cmd) else subprocess.Popen(cmd, shell=True)
                        else:
                            subprocess.Popen([cmd], stderr=subprocess.DEVNULL)
                        return f"Launched {key.title()}, boss."
                    except Exception:
                        continue

    # Generic URL fallback
    if target.startswith("http://") or target.startswith("https://"):
        webbrowser.open(target)
        return f"Opened {target} in browser, boss."

    return f"Could not find app or web shortcut for '{app_name}'."

def open_url(url: str) -> str:
    try:
        webbrowser.open(url)
        return f"Opened {url} in browser."
    except Exception as e:
        return f"[ERROR] {e}"

def get_available_apps() -> dict:
    return {
        "browser_apps": list(BROWSER_APPS.keys()),
        "system_apps": list(SYSTEM_APPS.keys())
    }

    name = app_name.lower().strip()

    # Media control commands
    if any(x in name for x in ["pause", "stop music", "stop playing"]):
        return play_pause()
    if any(x in name for x in ["next song", "next track", "skip"]):
        return next_track()
    if any(x in name for x in ["previous", "prev song", "last song"]):
        return prev_track()
    if "now playing" in name or "what's playing" in name:
        return get_now_playing()

    # Browser apps
    for key, url in BROWSER_APPS.items():
        if key in name or name in key:
            try:
                subprocess.Popen(["xdg-open", url], stderr=subprocess.DEVNULL)
                return f"Opening {key.capitalize()} in browser..."
            except Exception as e:
                return f"[ERROR] {e}"

    # System apps
    for key, cmd in SYSTEM_APPS.items():
        if key in name:
            try:
                subprocess.Popen(cmd, stderr=subprocess.DEVNULL)
                return f"Opening {key}..."
            except Exception as e:
                return f"[ERROR] {e}"

    # Try direct launch
    try:
        subprocess.Popen([name], stderr=subprocess.DEVNULL)
        return f"Launching {name}..."
    except Exception:
        return f"[NOT FOUND] Don't know how to open '{app_name}'."

def open_url(url: str) -> str:
    if not url.startswith("http"):
        url = "https://" + url
    try:
        subprocess.Popen(["xdg-open", url], stderr=subprocess.DEVNULL)
        return f"Opening {url}..."
    except Exception as e:
        return f"[ERROR] {e}"

def get_available_apps() -> str:
    browser = ", ".join(BROWSER_APPS.keys())
    media = "play/pause, next, previous, stop, now playing, volume"
    return f"Browser apps: {browser}\nMedia controls: {media}"
