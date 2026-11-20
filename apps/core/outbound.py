"""Outbound HTTP to Google services through ``AI_HTTP_PROXY`` (Tor here).

Google often refuses a Tor exit node: an HTML 403 page instead of the API's
JSON, a response cut off half-way, or a dropped connection. Tor puts streams
with different SOCKS credentials on different circuits (IsolateSOCKSAuth, on
by default), so new credentials mean a new exit node - the same trick as
``GeminiClient._proxy_url``. Used by the YouTube video suggestions
(apps/learner/videos.py) and the transcript import (apps/documents/youtube.py).

When Google refuses circuit after circuit (``AI_PROXY_DIRECT_AFTER`` in a
row) the machine's own connection is used for ``AI_PROXY_DIRECT_MINUTES``,
as the Gemini client does; a failure on that direct path goes back to the
proxy at once (a machine whose only way out is Tor).
"""

from __future__ import annotations

import logging
import threading
import time

import requests
from django.conf import settings

logger = logging.getLogger("studymate.ai")

#: Refusals further apart than this (seconds) do not count as "in a row".
_FAILURE_WINDOW = 60.0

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
        #: time.monotonic() until which requests bypass the proxy.
        self._direct_until = 0.0
        #: Refusals in a row, and when the last one happened.
        self._failures = 0
        self._last_failure = 0.0

    def bypassing(self) -> bool:
        """Is the direct connection in use (circuit after circuit was refused)?"""
        return bool(self._direct_until) and time.monotonic() < self._direct_until

    @staticmethod
    def base() -> str:
        return (getattr(settings, "AI_HTTP_PROXY", "") or "").strip()

    def can_rotate(self) -> bool:
        """Only a SOCKS proxy without its own credentials can be asked for a new circuit."""
        proxy = self.base()
        return proxy.lower().startswith("socks") and "@" not in proxy and "://" in proxy

    def url(self) -> str:
        proxy = self.base()
        if proxy and self.bypassing():
            return ""
        if not proxy or not self._circuit or not self.can_rotate():
            return proxy
        scheme, rest = proxy.split("://", 1)
        return f"{scheme}://{self.name}{self._circuit}:circuit@{rest}"

    def proxies(self) -> dict | None:
        """The ``proxies=`` argument for ``requests`` (``None`` without a proxy)."""
        url = self.url()
        return {"http": url, "https": url} if url else None

    def rotate(self) -> None:
        """The request was refused or failed: a new circuit next time.

        After ``AI_PROXY_DIRECT_AFTER`` refusals in a row, the direct
        connection; a failure on the direct path goes back to the proxy.
        """
        with self._lock:
            now = time.monotonic()
            if self.bypassing():
                self._direct_until = 0.0
                self._failures = 0
                logger.warning("%s: the direct connection failed too; back to the proxy.", self.name)
                return
            self._circuit = (self._circuit % 10_000) + 1
            if now - self._last_failure > _FAILURE_WINDOW:
                self._failures = 0
            self._failures += 1
            self._last_failure = now
            minutes = float(getattr(settings, "AI_PROXY_DIRECT_MINUTES", 0) or 0)
            after = max(1, int(getattr(settings, "AI_PROXY_DIRECT_AFTER", 3) or 1))
            if minutes > 0 and self.base() and self._failures >= after:
                self._direct_until = now + minutes * 60
                self._failures = 0
                logger.warning("%s: %d proxy circuits refused in a row; using the direct connection for %.0f min.",
                               self.name, after, minutes)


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
