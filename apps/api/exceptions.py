"""Uniform API error handling.

Every error response uses the same envelope so the front-end can render it
without special-casing each status code:

``{"error": {"code": "...", "message": "...", "details": {...}}}``
"""

from __future__ import annotations

import logging
import math
import re

from django.core.exceptions import ValidationError as DjangoValidationError
from django.http import Http404
from rest_framework import status
from rest_framework.exceptions import APIException, Throttled
from rest_framework.response import Response
from rest_framework.views import exception_handler

logger = logging.getLogger("studymate.api")


#: What a student reads when an AI call fails; the provider's details go to the log.
AI_UNAVAILABLE_MESSAGE = "The AI service couldn't be reached just now. Please try again in a moment."
AI_BUSY_MESSAGE = "The AI is busy right now (too many requests). Please try again in a minute."


def ai_error_message(exc: Exception) -> str:
    """A student-facing message for a failed AI call.

    Provider errors carry Google's HTML error pages, SDK reprs and request
    details: never show them. Messages written for students
    (``UserFacingAIError``) are shown as they are.
    """
    from apps.ai_engine.exceptions import RateLimitError, UserFacingAIError

    if isinstance(exc, UserFacingAIError):
        return str(exc)
    if isinstance(exc, RateLimitError):
        return AI_BUSY_MESSAGE
    return AI_UNAVAILABLE_MESSAGE


def _envelope(code: str, message: str, details=None, http_status=400) -> Response:
    body = {"error": {"code": code, "message": message}}
    if details:
        body["error"]["details"] = details
    return Response(body, status=http_status)


def _merge_field_errors(body: dict, details) -> dict:
    """Surface field-level validation errors at the top level too.

    The front-end reads ``response.code`` / ``response.password`` directly
    for form errors, so the field keys are copied up next to the ``error``
    envelope instead of being buried inside it.
    """
    if not isinstance(details, dict):
        return body
    for key, value in details.items():
        if key in body:
            continue
        if isinstance(value, (list, tuple)):
            body[key] = [
                item if isinstance(item, str) else str(item) for item in value
            ]
        else:
            body[key] = value
    return body


_KEPT_HEADERS = {"retry-after", "www-authenticate", "allow"}
_DRF_WAIT_SUFFIX = re.compile(r"\s*Expected available in \d+ seconds?\.\s*$")


def _wait_text(seconds) -> str:
    """'in 54 minutes' / 'in 2 hours' / 'later' for a throttle's wait."""
    if not seconds:
        return "later"
    minutes = max(1, math.ceil(seconds / 60))
    if minutes < 90:
        return f"in {minutes} minute{'' if minutes == 1 else 's'}"
    hours = round(minutes / 60)
    return f"in {hours} hour{'' if hours == 1 else 's'}"


def throttled_message(exc: Throttled) -> str:
    """What a student reads on a 429: a throttle's own message, else plain words (never DRF's seconds)."""
    text = _DRF_WAIT_SUFFIX.sub("", str(exc.detail)).strip()
    if text and not text.startswith(str(Throttled.default_detail)):
        return text
    return f"You have done this many times in a short while. Please try again {_wait_text(exc.wait)}."


def custom_exception_handler(exc, context):
    """DRF exception handler producing the standard error envelope."""
    if isinstance(exc, Http404):
        return _envelope("not_found", "The requested resource was not found.", http_status=404)

    if isinstance(exc, DjangoValidationError):
        return _envelope(
            "validation_error",
            "The submitted data is invalid.",
            details=getattr(exc, "message_dict", None) or list(exc.messages),
            http_status=400,
        )

    if isinstance(exc, APIException):
        response = exception_handler(exc, context)
        if response is None:
            return None

        detail = response.data
        code = getattr(exc, "default_code", "error")
        message = "The request could not be completed."

        if isinstance(detail, dict) and "detail" in detail:
            message = str(detail["detail"])
        elif isinstance(detail, list) and detail:
            message = str(detail[0])
        elif isinstance(detail, str):
            message = detail

        if response.status_code == status.HTTP_429_TOO_MANY_REQUESTS:
            code = "rate_limited"
            if isinstance(exc, Throttled):
                message = throttled_message(exc)
                detail = message
        elif response.status_code == status.HTTP_403_FORBIDDEN:
            code = "forbidden"
        elif response.status_code == status.HTTP_404_NOT_FOUND:
            code = "not_found"

        body = {
            "error": {
                "code": code,
                "message": message,
            }
        }
        if detail:
            body["error"]["details"] = detail
        body = _merge_field_errors(body, detail)
        # Keep the headers DRF set (Retry-After on 429, WWW-Authenticate on 401, Allow on 405).
        kept = {k: v for k, v in response.items() if k.lower() in _KEPT_HEADERS}
        return Response(body, status=response.status_code, headers=kept)

    logger.exception("Unhandled API exception: %s", exc)
    return _envelope(
        "server_error",
        "An unexpected error occurred. Please try again.",
        http_status=500,
    )
