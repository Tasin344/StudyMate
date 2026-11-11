"""Request-scoped context for StudyMate AI.

Adds a stable request id used to correlate log lines, and exposes the
authenticated user's timezone-aware activity marker to templates.
"""

import os
import re
import uuid

_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


class ContentSecurityPolicyMiddleware:
    """Set a Content-Security-Policy header on every response.

    The policy is deliberately permissive about inline scripts and styles,
    because the templates still use them; the goal is to (a) lock down the
    origins that may load resources, (b) forbid framing, and (c) enable
    report-only mode in development so violations surface without breaking
    the page.  Set ``CSP_REPORT_ONLY=1`` to switch to report-only.
    """

    def __init__(self, get_response):
        self.get_response = get_response
        from django.conf import settings

        self.report_only = bool(getattr(settings, "CSP_REPORT_ONLY", False))

    def __call__(self, request):
        import secrets

        nonce = secrets.token_urlsafe(16)
        # Expose the nonce to templates so inline <script> blocks can carry it.
        request.csp_nonce = nonce
        response = self.get_response(request)
        policy = (
            "default-src 'self'; "
            f"script-src 'self' 'nonce-{nonce}' 'unsafe-eval' https://cdn.jsdelivr.net; "
            "style-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net https://fonts.googleapis.com; "
            "font-src 'self' https://fonts.gstatic.com https://cdn.jsdelivr.net data:; "
            "img-src 'self' data: blob: https:; "
            "connect-src 'self'; "
            "frame-ancestors 'none'; "
            "base-uri 'self'; "
            "form-action 'self';"
        )
        header = "Content-Security-Policy-Report-Only" if self.report_only else "Content-Security-Policy"
        try:
            response[header] = policy
        except Exception:  # noqa: BLE001
            pass
        return response


class RequestContextMiddleware:
    """Attach a unique request id to every request for log correlation.

    The id is also put in a context variable, so that the log lines
    written by code that has no access to the request - the model
    clients, the database layer - carry it as well.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        from studymate.context import new_request_id, set_request_id

        raw = request.headers.get("X-Request-ID")
        if raw and _REQUEST_ID_RE.fullmatch(raw):
            request.request_id = raw
        else:
            request.request_id = uuid.uuid4().hex[:12]
        token = set_request_id(request.request_id)
        response = None
        try:
            response = self.get_response(request)
        except Exception as exc:  # noqa: BLE001
            import logging

            logger = logging.getLogger("studymate.middleware")
            logger.exception("Unhandled exception for request %s", request.request_id)
            try:
                from django.core.handlers.exception import response_for_exception

                response = response_for_exception(request, exc)
            except Exception:  # noqa: BLE001
                logger.exception(
                    "response_for_exception failed for request %s", request.request_id
                )
                from django.http import HttpResponse

                response = HttpResponse(status=500)
        finally:
            from studymate.context import request_id_var

            if response is None:
                from django.http import HttpResponse

                response = HttpResponse(status=500)
            try:
                if hasattr(response, "__setitem__"):
                    response["X-Request-ID"] = request.request_id
            except Exception:  # noqa: BLE001
                pass
            try:
                request_id_var.reset(token)
            except Exception:  # noqa: BLE001
                pass
        return response
