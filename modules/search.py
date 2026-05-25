"""
SPIDEY — Web Search Module (Phase 3)
Uses Tavily API for real-time web search
"""

import urllib.request
import urllib.error
import json
import os
from dotenv import load_dotenv

load_dotenv()

TAVILY_API_KEY = os.getenv("TAVILY_API_KEY", "")
TAVILY_URL = "https://api.tavily.com/search"

def search_web(query: str, max_results: int = 5) -> str:
    """Search the web and return a clean summary for Spidey to use."""
    if not TAVILY_API_KEY:
        return "[SEARCH ERROR] TAVILY_API_KEY not set in .env"
    try:
        payload = json.dumps({
            "api_key": TAVILY_API_KEY,
            "query": query,
            "search_depth": "basic",
            "max_results": max_results,
            "include_answer": True,
        }).encode()
        req = urllib.request.Request(
            TAVILY_URL,
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST"
        )
        with urllib.request.urlopen(req, timeout=10) as resp:
            data = json.loads(resp.read())

        parts = []
        if data.get("answer"):
            parts.append(f"SUMMARY: {data['answer']}")
        for r in data.get("results", [])[:3]:
            title = r.get("title", "")
            content = r.get("content", "")[:200]
            url = r.get("url", "")
            parts.append(f"- {title}: {content} ({url})")

        return "\n".join(parts) if parts else "No results found."

    except urllib.error.URLError as e:
        return f"[SEARCH ERROR] Network error: {str(e)}"
    except Exception as e:
        return f"[SEARCH ERROR] {str(e)}"

def should_search(message: str) -> bool:
    """Decide if a message needs a web search."""
    triggers = [
        "news", "latest", "current", "today", "weather", "price",
        "who is", "what is", "when is", "where is", "how much",
        "search", "find", "look up", "tell me about", "what happened",
        "score", "result", "update", "release", "announced", "trending",
        "stock", "crypto", "temperature", "forecast", "headlines",
    ]
    msg = message.lower()
    return any(t in msg for t in triggers)
