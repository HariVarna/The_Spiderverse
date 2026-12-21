"""
SPIDEY — File Access Module (Phase 5)
Whitelisted folder access — read, search, open files
"""

import os
import platform
import subprocess
import mimetypes
from pathlib import Path
from datetime import datetime

# ── Whitelisted folders ────────────────────────────────────────────────────────
HOME = Path.home()
WHITELIST = [
    HOME / "Downloads",
    HOME / "Documents",
    HOME / "Desktop",
    HOME / "Pictures",
    HOME / "Music",
    HOME / "Videos",
]

def _is_allowed(path: Path) -> bool:
    try:
        resolved = path.resolve(strict=False)
    except OSError:
        return False
    for w in WHITELIST:
        try:
            if resolved.is_relative_to(w.resolve(strict=False)):
                return True
        except OSError:
            continue
    return False

def search_files(query: str, folder: str = None) -> str:
    """Search for files by name across whitelisted folders."""
    if folder:
        target = Path(folder).expanduser()
        if not _is_allowed(target):
            return "[DENIED] Folder is outside whitelisted directories."
        folders = [target.resolve(strict=False)]
    else:
        folders = WHITELIST
    results = []
    query_lower = query.lower()
    for folder_path in folders:
        if not folder_path.exists():
            continue
        try:
            for f in folder_path.rglob("*"):
                try:
                    if query_lower in f.name.lower() and f.is_file():
                        size = f.stat().st_size
                        size_str = f"{size//1024}KB" if size > 1024 else f"{size}B"
                        results.append(f"• {f.name} ({size_str}) — {f.parent}")
                        if len(results) >= 10:
                            break
                except OSError:
                    continue
        except OSError:
            continue
        if len(results) >= 10:
            break
    if not results:
        return f"No files found matching '{query}' in whitelisted folders."
    return f"Found {len(results)} file(s):\n" + "\n".join(results)

def open_file(path_str: str) -> str:
    """Open a file using the system default app."""
    path = Path(path_str).expanduser().resolve(strict=False)
    if not _is_allowed(path):
        return f"[DENIED] {path} is outside whitelisted folders."
    if not path.exists():
        # Try searching for it
        results = search_files(path_str)
        return f"File not found directly. Search results:\n{results}"
    try:
        if os.name == 'nt':
            os.startfile(str(path))
        elif platform.system() == 'Darwin':
            subprocess.Popen(["open", str(path)], stderr=subprocess.DEVNULL)
        else:
            subprocess.Popen(["xdg-open", str(path)], stderr=subprocess.DEVNULL)
        return f"Opening {path.name}..."
    except Exception as e:
        return f"[ERROR] Could not open file: {e}"

def list_folder(folder_str: str = "Downloads") -> str:
    """List contents of a whitelisted folder."""
    folder_map = {
        "downloads": HOME / "Downloads",
        "documents": HOME / "Documents",
        "desktop": HOME / "Desktop",
        "pictures": HOME / "Pictures",
        "music": HOME / "Music",
        "videos": HOME / "Videos",
    }
    folder = folder_map.get(folder_str.lower(), HOME / "Downloads")
    if not folder.exists():
        return f"Folder {folder} does not exist."
    items = list(folder.iterdir())
    files = [i for i in items if i.is_file()]
    dirs = [i for i in items if i.is_dir()]
    result = f"📁 {folder.name} — {len(files)} files, {len(dirs)} folders\n"
    for d in sorted(dirs)[:5]:
        result += f"  📂 {d.name}/\n"
    for f in sorted(files, key=lambda x: x.stat().st_mtime, reverse=True)[:10]:
        size = f.stat().st_size
        size_str = f"{size//1024}KB" if size > 1024 else f"{size}B"
        result += f"  📄 {f.name} ({size_str})\n"
    return result

def read_file(path_str: str, max_chars: int = 2000) -> str:
    """Read a text file and return its contents."""
    path = Path(path_str).expanduser().resolve(strict=False)
    if not _is_allowed(path):
        return f"[DENIED] Outside whitelisted folders."
    if not path.exists():
        return f"File not found: {path_str}"
    mime, _ = mimetypes.guess_type(str(path))
    if mime and not mime.startswith("text"):
        return f"[SKIP] {path.name} is not a text file ({mime})."
    try:
        content = path.read_text(errors="ignore")
        if len(content) > max_chars:
            content = content[:max_chars] + f"\n... (truncated, {len(content)} chars total)"
        return f"📄 {path.name}:\n{content}"
    except Exception as e:
        return f"[ERROR] Could not read file: {e}"

def get_file_info(path_str: str) -> str:
    """Get info about a file."""
    path = Path(path_str).expanduser().resolve(strict=False)
    if not _is_allowed(path):
        return f"[DENIED] Outside whitelisted folders."
    if not path.exists():
        return f"File not found: {path_str}"
    stat = path.stat()
    modified = datetime.fromtimestamp(stat.st_mtime).strftime("%d %b %Y %H:%M")
    size = stat.st_size
    size_str = f"{size//1024//1024}MB" if size > 1024*1024 else f"{size//1024}KB" if size > 1024 else f"{size}B"
    mime, _ = mimetypes.guess_type(str(path))
    return (f"📄 {path.name}\n"
            f"  Path: {path}\n"
            f"  Size: {size_str}\n"
            f"  Type: {mime or 'unknown'}\n"
            f"  Modified: {modified}")
