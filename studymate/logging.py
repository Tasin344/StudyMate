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
    """Add the current request id to every record."""

    def filter(self, record: logging.LogRecord) -> bool:
        record.request_id = get_request_id()
        return True


class JsonFormatter(logging.Formatter):
    """One JSON object per log line."""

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

        # Anything the caller attached, e.g. ``extra={"user_id": 3}``.
        for key, value in record.__dict__.items():
            if key not in _RESERVED and not key.startswith("_"):
                if key not in payload:
                    payload[key] = value

        return json.dumps(payload, default=str)
