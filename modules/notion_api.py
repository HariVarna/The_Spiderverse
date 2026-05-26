"""
SPIDEY — Notion Module (Phase 5)
Read and write Notion pages via API
"""

import os
import json
import urllib.request
import urllib.error
from dotenv import load_dotenv

load_dotenv()

NOTION_TOKEN = os.getenv("NOTION_TOKEN", "")
NOTION_VERSION = "2022-06-28"
BASE_URL = "https://api.notion.com/v1"

def _headers():
    return {
        "Authorization": f"Bearer {NOTION_TOKEN}",
        "Content-Type": "application/json",
        "Notion-Version": NOTION_VERSION
    }

def _request(method: str, endpoint: str, data: dict = None) -> dict:
    url = f"{BASE_URL}/{endpoint}"
    payload = json.dumps(data).encode() if data else None
    req = urllib.request.Request(url, data=payload, headers=_headers(), method=method)
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return json.loads(resp.read())
    except urllib.error.HTTPError as e:
        return {"error": e.read().decode()}
    except Exception as e:
        return {"error": str(e)}

def search_notion(query: str) -> str:
    """Search across all Notion pages."""
    if not NOTION_TOKEN:
        return "[ERROR] NOTION_TOKEN not set in .env"
    result = _request("POST", "search", {
        "query": query,
        "sort": {"direction": "descending", "timestamp": "last_edited_time"}
    })
    if "error" in result:
        return f"[ERROR] {result['error']}"
    items = result.get("results", [])
    if not items:
        return f"No Notion pages found for '{query}'"
    lines = [f"Found {len(items)} page(s) in Notion:"]
    for item in items[:5]:
        title = "Untitled"
        props = item.get("properties", {})
        for prop in props.values():
            if prop.get("type") == "title":
                title_arr = prop.get("title", [])
                if title_arr:
                    title = title_arr[0].get("plain_text", "Untitled")
                    break
        url = item.get("url", "")
        edited = item.get("last_edited_time", "")[:10]
        lines.append(f"• {title} (edited: {edited}) — {url}")
    return "\n".join(lines)

def get_page_content(page_id: str) -> str:
    """Get the content of a Notion page."""
    if not NOTION_TOKEN:
        return "[ERROR] NOTION_TOKEN not set in .env"
    result = _request("GET", f"blocks/{page_id}/children")
    if "error" in result:
        return f"[ERROR] {result['error']}"
    blocks = result.get("results", [])
    lines = []
    for block in blocks[:20]:
        btype = block.get("type", "")
        content = block.get(btype, {})
        rich_text = content.get("rich_text", [])
        text = "".join([t.get("plain_text", "") for t in rich_text])
        if text:
            lines.append(text)
    return "\n".join(lines) if lines else "Page appears to be empty."

def list_databases() -> str:
    """List all Notion databases."""
    if not NOTION_TOKEN:
        return "[ERROR] NOTION_TOKEN not set in .env"
    result = _request("POST", "search", {"filter": {"value": "database", "property": "object"}})
    if "error" in result:
        return f"[ERROR] {result['error']}"
    dbs = result.get("results", [])
    if not dbs:
        return "No databases found. Make sure you've shared them with your Spidey integration."
    lines = [f"Found {len(dbs)} database(s):"]
    for db in dbs:
        title_arr = db.get("title", [])
        title = title_arr[0].get("plain_text", "Untitled") if title_arr else "Untitled"
        db_id = db.get("id", "")
        lines.append(f"• {title} (ID: {db_id})")
    return "\n".join(lines)
