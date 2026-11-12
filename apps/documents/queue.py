"""Public entry point for (re)queueing document processing."""

from __future__ import annotations


def enqueue_processing(document) -> None:
    """Queue ``document`` for processing (inline when no broker is available)."""
    from apps.api.views_documents import _enqueue_processing

    _enqueue_processing(document)
