"""
SPIDEY — Automated Voice Typing & Hands-Free Automation Module
Types responses automatically on behalf of the user or executes keyboard shortcuts.
"""

import time
import subprocess
import platform

IS_WINDOWS = platform.system() == "Windows"

def _escape_sendkeys(text: str) -> str:
    """Escape SendKeys special characters so literal text cannot trigger hotkeys."""
    special = {"{": "{{}", "}": "{}}", "+": "{+}", "^": "{^}", "%": "{%}", "~": "{~}", "(": "{(}", ")": "{)}", "[": "{[}", "]": "{]}"}
    return "".join(special.get(ch, ch) for ch in text)

def type_text(text: str, delay: float = 0.02) -> str:
    """Type out text automatically on behalf of user into active application."""
    try:
        import pyautogui
        pyautogui.write(text, interval=delay)
        return f"Typed out {len(text)} characters automatically, boss."
    except Exception:
        # Fallback to PowerShell SendKeys on Windows via stdin (no command-line interpolation)
        if IS_WINDOWS:
            try:
                escaped = _escape_sendkeys(text)
                ps_cmd = "$txt = [Console]::In.ReadToEnd(); $wsh = New-Object -ComObject WScript.Shell; $wsh.SendKeys($txt)"
                subprocess.run(["powershell", "-NoProfile", "-Command", ps_cmd], input=escaped, text=True, capture_output=True)
                return f"Typed out {len(text)} characters via SendKeys, boss."
            except Exception as e:
                return f"[ERROR] Could not type text: {e}"
        return "[ERROR] Automated typing requires pyautogui library."

def press_hotkey(*keys) -> str:
    """Press a hotkey combination (e.g. ('ctrl', 'c'), ('alt', 'tab'))."""
    try:
        import pyautogui
        pyautogui.hotkey(*keys)
        return f"Pressed hotkey: {'+'.join(keys)}"
    except Exception:
        return "[ERROR] Hotkey automation requires pyautogui library."
