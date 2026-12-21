"""
ARACHNOS — Computer Interaction & Safe Automation Engine V2
Supports Windows and Linux platform adapters, runtime capability detection,
action permission levels, timeouts, cancellation, and execution logs.
"""

import concurrent.futures
import ctypes
import platform
import shutil
import subprocess
import threading
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any, Dict, List, Optional


class AutomationLevel(str, Enum):
    READ_ONLY = "read_only"
    REVERSIBLE = "reversible"
    SENSITIVE = "sensitive"
    DESTRUCTIVE = "destructive"


@dataclass
class AutomationResult:
    ok: bool
    action: str
    level: AutomationLevel
    message: str
    data: Any = None
    requires_confirmation: bool = False


def _escape_sendkeys(text: str) -> str:
    """Escape SendKeys special characters so literal text cannot trigger hotkeys."""
    special = {
        "{": "{{}", "}": "{}}", "+": "{+}", "^": "{^}", "%": "{%}",
        "~": "{~}", "(": "{(}", ")": "{)}", "[": "{[}", "]": "{]}",
    }
    return "".join(special.get(ch, ch) for ch in text)


class PlatformAdapter:
    name: str = "generic"

    def detect_capabilities(self) -> Dict[str, Any]:
        raise NotImplementedError

    def get_active_window(self) -> str:
        raise NotImplementedError

    def list_windows(self) -> List[str]:
        raise NotImplementedError

    def move_mouse(self, x: int, y: int) -> str:
        raise NotImplementedError

    def click_mouse(self, x: Optional[int], y: Optional[int], button: str = "left", clicks: int = 1) -> str:
        raise NotImplementedError

    def type_text(self, text: str, delay: float = 0.02) -> str:
        raise NotImplementedError

    def press_hotkey(self, keys: List[str]) -> str:
        raise NotImplementedError


class WindowsAdapter(PlatformAdapter):
    name = "windows"

    def detect_capabilities(self) -> Dict[str, Any]:
        has_pyautogui = False
        try:
            import pyautogui  # noqa: F401
            has_pyautogui = True
        except Exception:
            pass
        return {
            "platform": "Windows",
            "window_awareness": True,
            "mouse_control": True,
            "keyboard_input": True,
            "pyautogui_available": has_pyautogui,
        }

    def get_active_window(self) -> str:
        user32 = ctypes.windll.user32
        hwnd = user32.GetForegroundWindow()
        if not hwnd:
            return "No active window"
        length = user32.GetWindowTextLengthW(hwnd)
        buf = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buf, length + 1)
        return buf.value or "Untitled window"

    def list_windows(self) -> List[str]:
        user32 = ctypes.windll.user32
        titles: List[str] = []
        EnumWindowsProc = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)

        def _cb(hwnd, _lparam):
            if user32.IsWindowVisible(hwnd):
                length = user32.GetWindowTextLengthW(hwnd)
                if length > 0:
                    buf = ctypes.create_unicode_buffer(length + 1)
                    user32.GetWindowTextW(hwnd, buf, length + 1)
                    if buf.value.strip():
                        titles.append(buf.value.strip())
            return True

        user32.EnumWindows(EnumWindowsProc(_cb), 0)
        return titles[:30]

    def move_mouse(self, x: int, y: int) -> str:
        try:
            import pyautogui
            pyautogui.moveTo(x, y)
        except Exception:
            ctypes.windll.user32.SetCursorPos(int(x), int(y))
        return f"Moved mouse to ({x}, {y})."

    def click_mouse(self, x: Optional[int], y: Optional[int], button: str = "left", clicks: int = 1) -> str:
        try:
            import pyautogui
            pyautogui.click(x=x, y=y, button=button, clicks=clicks)
            return f"Clicked {button} button ({clicks}x)."
        except Exception:
            user32 = ctypes.windll.user32
            if x is not None and y is not None:
                user32.SetCursorPos(int(x), int(y))
            down, up = (0x0002, 0x0004) if button == "left" else (0x0008, 0x0010)
            for _ in range(max(1, clicks)):
                user32.mouse_event(down, 0, 0, 0, 0)
                user32.mouse_event(up, 0, 0, 0, 0)
            return f"Clicked {button} button ({clicks}x) via Win32."

    def type_text(self, text: str, delay: float = 0.02) -> str:
        try:
            import pyautogui
            pyautogui.write(text, interval=delay)
            return f"Typed out {len(text)} characters automatically, boss."
        except Exception:
            escaped = _escape_sendkeys(text)
            ps_cmd = "$txt = [Console]::In.ReadToEnd(); $wsh = New-Object -ComObject WScript.Shell; $wsh.SendKeys($txt)"
            subprocess.run(["powershell", "-NoProfile", "-Command", ps_cmd], input=escaped, text=True, capture_output=True)
            return f"Typed out {len(text)} characters via SendKeys, boss."

    def press_hotkey(self, keys: List[str]) -> str:
        try:
            import pyautogui
            pyautogui.hotkey(*keys)
            return f"Pressed hotkey: {'+'.join(keys)}"
        except Exception as e:
            raise RuntimeError(f"Hotkey automation requires pyautogui on Windows: {e}")


class LinuxAdapter(PlatformAdapter):
    name = "linux"

    def detect_capabilities(self) -> Dict[str, Any]:
        has_pyautogui = False
        try:
            import pyautogui  # noqa: F401
            has_pyautogui = True
        except Exception:
            pass
        has_xdotool = bool(shutil.which("xdotool"))
        has_wmctrl = bool(shutil.which("wmctrl"))
        return {
            "platform": "Linux",
            "window_awareness": has_xdotool or has_wmctrl,
            "mouse_control": has_pyautogui or has_xdotool,
            "keyboard_input": has_pyautogui or has_xdotool,
            "pyautogui_available": has_pyautogui,
            "xdotool_available": has_xdotool,
            "wmctrl_available": has_wmctrl,
        }

    def get_active_window(self) -> str:
        if shutil.which("xdotool"):
            res = subprocess.run(["xdotool", "getactivewindow", "getwindowname"], capture_output=True, text=True, timeout=3)
            if res.returncode == 0 and res.stdout.strip():
                return res.stdout.strip()
        raise RuntimeError("Window inspection on Linux requires 'xdotool' (and an active X11/XWayland session).")

    def list_windows(self) -> List[str]:
        if shutil.which("wmctrl"):
            res = subprocess.run(["wmctrl", "-l"], capture_output=True, text=True, timeout=3)
            if res.returncode == 0:
                return [line.split(None, 3)[-1] for line in res.stdout.splitlines() if line.strip()][:30]
        raise RuntimeError("Listing windows on Linux requires 'wmctrl'.")

    def move_mouse(self, x: int, y: int) -> str:
        try:
            import pyautogui
            pyautogui.moveTo(x, y)
            return f"Moved mouse to ({x}, {y})."
        except Exception:
            if shutil.which("xdotool"):
                subprocess.run(["xdotool", "mousemove", str(int(x)), str(int(y))], check=True, timeout=3)
                return f"Moved mouse to ({x}, {y})."
            raise RuntimeError("Mouse movement on Linux requires 'pyautogui' or 'xdotool'.")

    def click_mouse(self, x: Optional[int], y: Optional[int], button: str = "left", clicks: int = 1) -> str:
        try:
            import pyautogui
            pyautogui.click(x=x, y=y, button=button, clicks=clicks)
            return f"Clicked {button} button ({clicks}x)."
        except Exception:
            if shutil.which("xdotool"):
                if x is not None and y is not None:
                    subprocess.run(["xdotool", "mousemove", str(int(x)), str(int(y))], check=True, timeout=3)
                btn_num = {"left": "1", "middle": "2", "right": "3"}.get(button, "1")
                subprocess.run(["xdotool", "click", "--repeat", str(max(1, clicks)), btn_num], check=True, timeout=3)
                return f"Clicked {button} button ({clicks}x)."
            raise RuntimeError("Mouse click on Linux requires 'pyautogui' or 'xdotool'.")

    def type_text(self, text: str, delay: float = 0.02) -> str:
        try:
            import pyautogui
            pyautogui.write(text, interval=delay)
            return f"Typed out {len(text)} characters automatically, boss."
        except Exception:
            if shutil.which("xdotool"):
                subprocess.run(["xdotool", "type", "--clearmodifiers", "--", text], check=True, timeout=5)
                return f"Typed out {len(text)} characters via xdotool."
            raise RuntimeError("Automated typing on Linux requires 'pyautogui' or 'xdotool'.")

    def press_hotkey(self, keys: List[str]) -> str:
        try:
            import pyautogui
            pyautogui.hotkey(*keys)
            return f"Pressed hotkey: {'+'.join(keys)}"
        except Exception:
            if shutil.which("xdotool"):
                subprocess.run(["xdotool", "key", "+".join(keys)], check=True, timeout=3)
                return f"Pressed hotkey: {'+'.join(keys)}"
            raise RuntimeError("Hotkey automation on Linux requires 'pyautogui' or 'xdotool'.")


ACTION_LEVELS: Dict[str, AutomationLevel] = {
    "detect_capabilities": AutomationLevel.READ_ONLY,
    "get_active_window": AutomationLevel.READ_ONLY,
    "list_windows": AutomationLevel.READ_ONLY,
    "move_mouse": AutomationLevel.REVERSIBLE,
    "click_mouse": AutomationLevel.SENSITIVE,
    "type_text": AutomationLevel.SENSITIVE,
    "press_hotkey": AutomationLevel.DESTRUCTIVE,
}


class ComputerInteractionService:
    """Modular, permission-gated OS interaction service with logging, timeouts, and cancellation."""

    def __init__(self, adapter: Optional[PlatformAdapter] = None):
        if adapter is not None:
            self.adapter = adapter
        elif platform.system() == "Windows":
            self.adapter = WindowsAdapter()
        else:
            self.adapter = LinuxAdapter()
        self._cancel_event = threading.Event()
        self._log: List[Dict[str, Any]] = []
        self._lock = threading.Lock()

    def _record(self, action: str, level: AutomationLevel, ok: bool, message: str) -> None:
        with self._lock:
            self._log.append({
                "timestamp": datetime.now().isoformat(),
                "action": action,
                "level": level.value,
                "ok": ok,
                "message": message[:200],
            })
            if len(self._log) > 100:
                self._log = self._log[-100:]

    def get_execution_log(self) -> List[Dict[str, Any]]:
        with self._lock:
            return list(self._log)

    def cancel(self) -> None:
        self._cancel_event.set()

    def detect_capabilities(self) -> Dict[str, Any]:
        return self.adapter.detect_capabilities()

    def execute(
        self,
        action: str,
        params: Optional[Dict[str, Any]] = None,
        confirmed: bool = False,
        timeout: float = 5.0,
    ) -> AutomationResult:
        if action not in ACTION_LEVELS:
            return AutomationResult(False, action, AutomationLevel.DESTRUCTIVE, f"Unsupported action '{action}'.")

        level = ACTION_LEVELS[action]
        if level in (AutomationLevel.SENSITIVE, AutomationLevel.DESTRUCTIVE) and not confirmed:
            msg = f"Action '{action}' ({level.value}) requires explicit user confirmation."
            self._record(action, level, False, msg)
            return AutomationResult(False, action, level, msg, requires_confirmation=True)

        self._cancel_event.clear()
        p = params or {}

        def _dispatch():
            if self._cancel_event.is_set():
                raise InterruptedError("Action cancelled.")
            if action == "detect_capabilities":
                return self.adapter.detect_capabilities()
            if action == "get_active_window":
                return self.adapter.get_active_window()
            if action == "list_windows":
                return self.adapter.list_windows()
            if action == "move_mouse":
                return self.adapter.move_mouse(int(p["x"]), int(p["y"]))
            if action == "click_mouse":
                return self.adapter.click_mouse(
                    p.get("x"), p.get("y"), p.get("button", "left"), int(p.get("clicks", 1))
                )
            if action == "type_text":
                return self.adapter.type_text(str(p.get("text", "")), float(p.get("delay", 0.02)))
            if action == "press_hotkey":
                keys = [str(k) for k in p.get("keys", []) if str(k).strip()]
                if not keys:
                    raise ValueError("No keys specified for hotkey.")
                return self.adapter.press_hotkey(keys)
            raise ValueError(f"Unknown action '{action}'.")

        try:
            with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
                fut = pool.submit(_dispatch)
                result = fut.result(timeout=timeout)
            msg = result if isinstance(result, str) else f"{action} completed."
            self._record(action, level, True, msg)
            return AutomationResult(True, action, level, msg, data=result)
        except concurrent.futures.TimeoutError:
            self.cancel()
            msg = f"Action '{action}' timed out after {timeout}s."
            self._record(action, level, False, msg)
            return AutomationResult(False, action, level, msg)
        except Exception as e:
            msg = f"[ERROR] {e}"
            self._record(action, level, False, msg)
            return AutomationResult(False, action, level, msg)


interaction_service = ComputerInteractionService()


# ── Backward-compatible helpers ────────────────────────────────────────────────
def type_text(text: str, delay: float = 0.02) -> str:
    res = interaction_service.execute("type_text", {"text": text, "delay": delay}, confirmed=True)
    return res.message


def press_hotkey(*keys) -> str:
    res = interaction_service.execute("press_hotkey", {"keys": list(keys)}, confirmed=True)
    return res.message
