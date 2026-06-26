"""
SPIDEY — App Launcher + Media Control (Phase 5)
Opens browser apps, controls Spotify via playerctl
"""

import subprocess
import platform
import os
import re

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
    "terminal": ["kitty"],
    "files": ["dolphin"],
    "vscode": ["code"],
    "cursor": ["cursor"],
}

# ── Playerctl media control ────────────────────────────────────────────────────
def _playerctl(cmd: list) -> str:
    try:
        result = subprocess.run(
            ["playerctl"] + cmd,
            capture_output=True, text=True, timeout=5
        )
        return result.stdout.strip()
    except FileNotFoundError:
        return "[ERROR] playerctl not installed. Run: sudo pacman -S playerctl"
    except Exception as e:
        return f"[ERROR] {e}"

def play_pause() -> str:
    _playerctl(["play-pause"])
    status = _playerctl(["status"])
    return f"Music {status.lower()}."

def next_track() -> str:
    _playerctl(["next"])
    title = _playerctl(["metadata", "title"])
    artist = _playerctl(["metadata", "artist"])
    return f"Skipped. Now playing: {title} — {artist}" if title else "Skipped to next track."

def prev_track() -> str:
    _playerctl(["previous"])
    title = _playerctl(["metadata", "title"])
    return f"Going back. Now playing: {title}" if title else "Going to previous track."

def stop_music() -> str:
    _playerctl(["stop"])
    return "Music stopped."

def get_now_playing() -> str:
    title = _playerctl(["metadata", "title"])
    artist = _playerctl(["metadata", "artist"])
    status = _playerctl(["status"])
    if not title:
        return "Nothing playing right now."
    return f"Now playing: {title} — {artist} ({status})"

def set_volume(level: int) -> str:
    level = max(0, min(100, level))
    try:
        subprocess.run(
            ["pactl", "set-sink-volume", "@DEFAULT_SINK@", f"{level}%"],
            check=False, capture_output=True
        )
        return f"Volume set to {level}%"
    except Exception as e:
        return f"[ERROR] {e}"

def play_song(song: str) -> str:
    """Open Spotify in browser and search for the song."""
    query = song.replace(" ", "%20")
    url = f"https://open.spotify.com/search/{query}"
    try:
        subprocess.Popen(["xdg-open", url], stderr=subprocess.DEVNULL)
        return f"Opened Spotify search for '{song}'. Click play on the song, boss."
    except Exception as e:
        return f"[ERROR] {e}"

# ── App launcher ───────────────────────────────────────────────────────────────
def open_app(app_name: str) -> str:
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
