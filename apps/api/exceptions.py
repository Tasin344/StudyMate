"""Uniform API error handling.

Every error response uses the same envelope so the front-end can render it
without special-casing each status code:

``{"error": {"code": "...", "message": "...", "details": {...}}}``
"""

from __future__ import annotations

import logging

from django.core.exceptions import ValidationError as DjangoValidationError
from django.http import Http404
from rest_framework import status
from rest_framework.exceptions import APIException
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
        return Response(body, status=response.status_code)

    logger.exception("Unhandled API exception: %s", exc)
    return _envelope(
        "server_error",
        "An unexpected error occurred. Please try again.",
        http_status=500,
    )
