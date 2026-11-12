"""Log formatters for a deployment.

Two things are added to the plain Django logging:

* the request id, so that the lines of one request can be found again
  after the fact;
* a JSON formatter, so that a log shipper can read the lines without
  having to guess where the message starts.
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone

from .context import get_request_id

#: The fields that are copied from a record into the JSON object.
_RESERVED = {
    "args",
    "asctime",
    "created",
    "exc_info",
    "exc_text",
    "filename",
    "funcName",
    "levelname",
    "levelno",
    "lineno",
    "module",
    "msecs",
    "message",
    "msg",
    "name",
    "pathname",
    "process",
    "processName",
    "relativeCreated",
    "stack_info",
    "taskName",
    "thread",
    "threadName",
}


class RequestIdFilter(logging.Filter):
    """Add the request id, the user id and the path to every record.

    The user id and the path come from ``studymate.log_context`` and are
    ``None`` outside a request (Celery, management commands).
    """

    def filter(self, record: logging.LogRecord) -> bool:
        from .log_context import (
            current_path,
            current_request_id,
            current_user_id,
            request_user_id,
        )

        # ``django.request`` logs 4xx/5xx after the middleware chain has
        # returned, but passes the request along as ``extra``.
        request = getattr(record, "request", None)
        if request is not None and hasattr(request, "path"):
            record.request_id = getattr(request, "request_id", "") or get_request_id()
            record.user_id = request_user_id(request)
            record.path = request.path
            return True
        record.request_id = get_request_id() or current_request_id()
        if not hasattr(record, "user_id"):
            record.user_id = current_user_id()
        if not hasattr(record, "path"):
            record.path = current_path()
        return True


class JsonFormatter(logging.Formatter):
    """One JSON object per log line.

    Always: ``timestamp``, ``level``, ``logger``, ``message``.  When known:
    ``request_id``, ``user_id``, ``path``, plus anything passed as
    ``extra=`` (empty values are left out).
    """

    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "timestamp": datetime.fromtimestamp(
                record.created, tz=timezone.utc
            ).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }

        request_id = getattr(record, "request_id", "") or get_request_id()
        if request_id:
            payload["request_id"] = request_id

        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        if record.stack_info:
            payload["stack"] = self.formatStack(record.stack_info)

        # Anything the caller attached, e.g. ``extra={"user_id": 3}``.  The
        # request object itself (``django.request``) is summarised by the
        # request_id/user_id/path fields instead of its repr.
        for key, value in record.__dict__.items():
            if key not in _RESERVED and key != "request" and not key.startswith("_"):
                if key not in payload and value is not None and value != "":
                    payload[key] = value

        return json.dumps(payload, default=str)
