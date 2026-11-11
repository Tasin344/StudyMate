"""Web search fallback.

Used only when the student's own material does not contain the answer and
the student explicitly opts in.  Results are returned as external sources and
are always labelled as such in the UI.
"""

from __future__ import annotations

import logging
import re
from typing import Any
from urllib.parse import parse_qs, urlparse

logger = logging.getLogger("studymate.ai")

#: Result snippets are truncated to this length before being sent to the model.
MAX_SNIPPET_CHARS = 1200

#: Only http(s) links are surfaced to the student.
_ALLOWED_SCHEMES = {"http", "https"}


def _clean_url(url: str) -> str | None:
    """Return a safe http(s) URL, or None if it is not usable."""
    if not url:
        return None
    try:
        parsed = urlparse(url)
    except ValueError:
        return None
    if parsed.scheme not in _ALLOWED_SCHEMES or not parsed.netloc:
        return None
    return url


def _unwrap_duckduckgo_url(url: str) -> str:
    """DuckDuckGo wraps results in a redirect; unwrap it when possible."""
    if "duckduckgo.com/l/" in url or "duckduckgo.com/duckduckgo.com/l/" in url:
        query = parse_qs(urlparse(url).query)
        target = query.get("uddg")
        if target:
            return target[0]
    return url


def search_web(query: str, max_results: int = 5) -> list[dict[str, Any]]:
    """Run a web search and return normalised results.

    Uses the DuckDuckGo search library, which needs no API key.  Any failure
    is swallowed and yields an empty list, because the web fallback is a
    convenience and must never break the chat flow.

    Args:
        query: the student's question.
        max_results: how many results to return.

    Returns:
        A list of dicts with ``title``, ``url``, ``snippet`` and ``source``.
    """
    query = (query or "").strip()
    if not query:
        return []

    try:
        from ddgs import DDGS
    except ImportError:
        logger.warning("ddgs is not installed; web search fallback is unavailable.")
        return []

    try:
        with DDGS(timeout=10) as ddgs:
            raw_results = list(ddgs.text(query, max_results=max_results))
    except Exception as exc:  # noqa: BLE001 - the fallback must never raise
        logger.warning("Web search failed: %s", exc)
        return []

    results: list[dict[str, Any]] = []
    for item in raw_results:
        url = _unwrap_duckduckgo_url(item.get("href") or item.get("url") or "")
        safe_url = _clean_url(url)
        if not safe_url:
            continue
        snippet = re.sub(r"\s+", " ", item.get("body") or item.get("snippet") or "").strip()
        results.append(
            {
                "title": (item.get("title") or "Untitled result").strip()[:300],
                "url": safe_url,
                "snippet": snippet[:MAX_SNIPPET_CHARS],
                "source": "web",
            }
        )
        if len(results) >= max_results:
            break

    return results
