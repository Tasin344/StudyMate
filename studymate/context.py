"""Request-scoped values that the logging machinery can see.

The request id lives in a :class:`~contextvars.ContextVar` rather than
on the request object, because the log records that matter are written
by code that has no access to the request - the Celery worker, the
model clients, the database layer.  The context variable is copied into
every task that the framework starts, so the value follows the work.
"""

from __future__ import annotations

import uuid
from contextvars import ContextVar

#: The id of the request that is being handled right now.
request_id_var: ContextVar[str] = ContextVar("request_id", default="")


def get_request_id() -> str:
    """The current request id, or an empty string outside a request."""
    return request_id_var.get()


def new_request_id() -> str:
    """A fresh request id."""
    return uuid.uuid4().hex[:12]


def set_request_id(value: str):
    """Set the current request id.

    Returns:
        The token that resets the context variable, so a caller can put
        it back when the request is over.
    """
    return request_id_var.set(value)
