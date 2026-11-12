"""Per-request logging context: the signed-in user and the path.

``LogContextMiddleware`` remembers the current request in a context
variable; ``studymate.logging.RequestIdFilter`` reads the user id and the
path from it when a record is written.  With ``LOG_REQUESTS`` on, the
middleware also writes one access line per request to ``studymate.request``.
"""

from __future__ import annotations

import logging
import time
from contextvars import ContextVar

from django.conf import settings
from django.utils.functional import empty

#: The request being handled right now (``None`` outside a request).
current_request: ContextVar = ContextVar("current_request", default=None)

request_logger = logging.getLogger("studymate.request")

#: Paths that are polled by machines; their access lines are DEBUG only.
_QUIET_PREFIXES = ("/health", "/static/", "/favicon")


def request_user_id(request):
    """The id of the authenticated user on ``request``, or ``None``.

    Never triggers a session/database lookup: a lazily resolved user that
    has not been looked at yet is skipped.  DRF writes the user it
    authenticated (token or session) back onto the Django request, so API
    requests are covered once the view has authenticated them.
    """
    user = getattr(request, "__dict__", {}).get("user")
    if user is None:
        return None
    wrapped = getattr(user, "_wrapped", user)
    if wrapped is None or wrapped is empty:  # SimpleLazyObject not resolved yet
        return None
    if getattr(wrapped, "is_authenticated", False):
        return wrapped.pk
    return None


def current_user_id():
    """The id of the authenticated user of the current request, or ``None``."""
    request = current_request.get()
    return request_user_id(request) if request is not None else None


def current_path():
    """The path of the current request, or ``None``."""
    return getattr(current_request.get(), "path", None)


def current_request_id() -> str:
    """The id ``RequestContextMiddleware`` gave the current request, or ``""``.

    Used after that (inner) middleware has already reset its context
    variable, e.g. for the access line.
    """
    return getattr(current_request.get(), "request_id", "") or ""


class LogContextMiddleware:
    """Expose the request to the log filter and optionally write an access line."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        token = current_request.set(request)
        started = time.monotonic()
        status = 500
        try:
            response = self.get_response(request)
            status = getattr(response, "status_code", 500)
            return response
        finally:
            if getattr(settings, "LOG_REQUESTS", False):
                self._access_line(request, status, started)
            current_request.reset(token)

    @staticmethod
    def _access_line(request, status: int, started: float) -> None:
        duration_ms = round((time.monotonic() - started) * 1000, 1)
        quiet = request.path.startswith(_QUIET_PREFIXES) and status < 400
        level = logging.DEBUG if quiet else (logging.WARNING if status >= 500 else logging.INFO)
        request_logger.log(
            level,
            "%s %s %s %sms",
            request.method,
            request.path,
            status,
            duration_ms,
            extra={"method": request.method, "status": status, "duration_ms": duration_ms},
        )
