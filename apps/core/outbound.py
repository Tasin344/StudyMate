"""Outbound HTTP to Google services through ``AI_HTTP_PROXY`` (Tor here).

Google often refuses a Tor exit node: an HTML 403 page instead of the API's
JSON, a response cut off half-way, or a dropped connection. Tor puts streams
with different SOCKS credentials on different circuits (IsolateSOCKSAuth, on
by default), so new credentials mean a new exit node - the same trick as
``GeminiClient._proxy_url``. Used by the YouTube video suggestions
(apps/learner/videos.py) and the transcript import (apps/documents/youtube.py).
"""

from __future__ import annotations

import threading

import requests
from django.conf import settings

#: Failures of the network path (not of the request) worth a new circuit.
CONNECTION_ERRORS = (
    requests.exceptions.ConnectionError,
    requests.exceptions.Timeout,
    requests.exceptions.ChunkedEncodingError,
    requests.exceptions.ContentDecodingError,
)


class ProxyCircuit:
    """``AI_HTTP_PROXY`` for ``requests``, with circuit rotation for SOCKS proxies."""

    def __init__(self, name: str):
        self.name = name
        self._circuit = 0
        self._lock = threading.Lock()

    @staticmethod
    def base() -> str:
        return (getattr(settings, "AI_HTTP_PROXY", "") or "").strip()

    def can_rotate(self) -> bool:
        """Only a SOCKS proxy without its own credentials can be asked for a new circuit."""
        proxy = self.base()
        return proxy.lower().startswith("socks") and "@" not in proxy and "://" in proxy

    def url(self) -> str:
        proxy = self.base()
        if not proxy or not self._circuit or not self.can_rotate():
            return proxy
        scheme, rest = proxy.split("://", 1)
        return f"{scheme}://{self.name}{self._circuit}:circuit@{rest}"

    def proxies(self) -> dict | None:
        """The ``proxies=`` argument for ``requests`` (``None`` without a proxy)."""
        url = self.url()
        return {"http": url, "https": url} if url else None

    def rotate(self) -> None:
        with self._lock:
            self._circuit = (self._circuit % 10_000) + 1


def looks_blocked(response) -> bool:
    """An HTML refusal page (Google's front end answering a Tor exit), not an API answer."""
    status = getattr(response, "status_code", 200)
    if not isinstance(status, int) or status not in (403, 429):
        return False
    headers = getattr(response, "headers", None) or {}
    try:
        content_type = str(headers.get("Content-Type", "") or headers.get("content-type", "")).lower()
    except AttributeError:
        content_type = ""
    if "html" in content_type:
        return True
    text = getattr(response, "text", "") or ""
    return isinstance(text, str) and text.lstrip()[:15].lower().startswith(("<!doctype", "<html"))


#: One circuit counter for every request to YouTube (search API and transcripts).
YOUTUBE_CIRCUIT = ProxyCircuit("studymate-yt")
