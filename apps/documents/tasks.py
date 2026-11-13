"""Celery tasks for the document processing pipeline.

Uploading a file returns immediately; the extraction, chunking and embedding
happen in a background worker so the HTTP request never blocks on the Gemini
API.
"""

from __future__ import annotations

import logging
import random

from celery import shared_task

logger = logging.getLogger("studymate.ai")

#: How long to wait before the first retry, in seconds.  Every further
#: attempt doubles it, with a little jitter so that a queue full of
#: documents does not retry in lockstep.
RETRY_BASE_DELAY = 60


def _is_transient(exc: Exception) -> bool:
    """Is this failure worth another attempt?

    A rate limit or a temporary network fault will clear on its own; a
    corrupt file or a missing API key will not, and retrying it only
    delays the error the user sees.
    """
    from apps.ai_engine.exceptions import GeminiError, RateLimitError

    if isinstance(exc, RateLimitError):
        return True
    if isinstance(exc, GeminiError):
        return bool(getattr(exc, "retryable", False))
    return False


def _can_retry(task) -> bool:
    """Can this attempt be handed back to the queue?

    Only a worker can retry a job.  When the task is run in the request
    thread - which is what happens when no broker is configured - there
    is nobody to hand it to, so the failure is reported at once.
    """
    request = task.request
    if getattr(request, "called_directly", False):
        return False
    return request.retries < task.max_retries


@shared_task(
    bind=True,
    name="documents.process_document",
    max_retries=3,
    default_retry_delay=RETRY_BASE_DELAY,
)
def process_document_task(self, document_id: str) -> dict:
    """Process one uploaded document.

    A transient failure - a rate limit, a dropped connection - puts the
    job back on the queue with a growing delay instead of losing the
    upload.  A failure that will not fix itself is reported straight
    away.

    Args:
        document_id: the UUID of the ``Document`` to process.

    Returns:
        A dict describing the outcome.
    """
    from apps.ai_engine.exceptions import AIEngineError
    from apps.ai_engine.extractors import ExtractionError
    from apps.core.models import UsageEvent
    from apps.core.usage import UsageCollector, record_ai_usage
    from apps.documents.models import Document
    from apps.documents.services import DocumentIndexer

    try:
        document = Document.objects.select_related("owner", "course").get(pk=document_id)
    except Document.DoesNotExist:
        logger.warning("Document %s no longer exists; nothing to process.", document_id)
        return {"status": "missing", "document_id": document_id}

    # The embeddings (and the auto-summary) are billed to the owner.
    collector = UsageCollector()
    try:
        indexer = DocumentIndexer()
        with collector.activate():
            result = indexer.index_document(document)
    except ExtractionError as exc:
        # A file that cannot be read will not read any better on a second
        # attempt, so this one fails immediately.
        logger.warning("Document %s could not be extracted: %s", document_id, exc)
        return _mark_failed(document, str(exc), collector)
    except AIEngineError as exc:
        if _is_transient(exc) and _can_retry(self):
            delay = RETRY_BASE_DELAY * (2**self.request.retries)
            delay += random.uniform(0, 30)
            logger.warning(
                "Document %s hit a transient failure (%s); retrying in %ss.",
                document_id, exc, int(delay),
            )
            raise self.retry(exc=exc, countdown=delay)
        logger.warning("Document %s failed: %s", document_id, exc)
        return _mark_failed(document, str(exc), collector)
    except Exception as exc:  # noqa: BLE001
        logger.exception("Unexpected error processing document %s", document_id)
        return _mark_failed(document, f"Unexpected error: {exc}", collector)

    try:
        record_ai_usage(
            document.owner,
            UsageEvent.EventType.DOCUMENT_PROCESSED,
            collector=collector,
            course=document.course,
            description=f"Indexed '{document.title}'",
            metadata={
                "pages": result.page_count,
                "chunks": result.chunk_count,
                "words": result.word_count,
            },
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("Could not record usage event for document %s: %s", document_id, exc)

    # The course's concept map picks up the new material (never raises).
    from apps.learner.tasks import on_document_processed

    on_document_processed(document)

    return {
        "status": "ready",
        "document_id": document_id,
        "pages": result.page_count,
        "chunks": result.chunk_count,
        "words": result.word_count,
        "vectors": result.vector_count,
    }


def _mark_failed(document, message: str, collector=None) -> dict:
    """Record a failed document and report it.

    Model calls made before the failure (``collector``) are billed on the
    failure event.
    """
    from apps.core.models import UsageEvent
    from apps.core.usage import record_ai_usage
    from django.db import transaction

    try:
        with transaction.atomic():
            document.mark_failed(message)
            record_ai_usage(
                document.owner,
                UsageEvent.EventType.DOCUMENT_FAILED,
                collector=collector,
                course=document.course,
                description=f"Processing failed for '{document.title}'",
            )
        return {
            "status": "failed",
            "document_id": str(document.pk),
            "error": message,
        }
    except Exception as exc:  # noqa: BLE001
        logger.warning(
            "Could not record failure for document %s: %s",
            getattr(document, "pk", document),
            exc,
        )
        return {
            "status": "failed",
            "document_id": str(getattr(document, "pk", document)),
            "error": message,
        }


@shared_task(name="documents.cleanup_orphan_vectors")
def cleanup_orphan_vectors() -> dict:
    """Remove vectors whose document no longer exists.

    Runs periodically to keep the vector store in step with MySQL after
    deletions that happened while the worker was offline.
    """
    from apps.documents.models import Document
    from apps.ai_engine.vector_store import VectorStore

    store = VectorStore()

    removed = 0
    try:
        # ChromaDB's ``get`` returns every vector; deleting in batches keeps
        # the memory use bounded for large collections.
        limit = 1000
        offset = 0
        while True:
            batch = store.collection.get(limit=limit, offset=offset, include=["metadatas"])
            ids = batch.get("ids") or []
            if not ids:
                break
            metadatas = batch.get("metadatas") or []
            deleted_in_batch = 0
            for index, vector_id in enumerate(ids):
                metadata = metadatas[index] if index < len(metadatas) else {}
                document_id = str((metadata or {}).get("document_id", ""))
                # Re-check existence at deletion time instead of trusting the
                # snapshot taken at the start of the run: a document may have
                # been created or deleted while the scan was running.
                document_id_str = str(document_id)
                # An id that is not even a valid primary key can never match a
                # row, so treat it as "document gone" without hitting the DB.
                try:
                    from uuid import UUID

                    UUID(document_id_str)
                except (ValueError, AttributeError, TypeError):
                    exists = False
                else:
                    try:
                        exists = Document.objects.filter(pk=document_id_str).exists()
                    except Exception as exc:  # noqa: BLE001
                        logger.warning(
                            "Could not check document %s existence; skipping deletion: %s",
                            document_id, exc,
                        )
                        exists = None
                if exists is False:
                    store.collection.delete(ids=[vector_id])
                    removed += 1
                    deleted_in_batch += 1
            if deleted_in_batch:
                offset = 0
            else:
                offset += len(ids)
                if len(ids) < limit:
                    break
    except Exception as exc:  # noqa: BLE001
        logger.warning("Vector cleanup failed: %s", exc)
        return {"status": "error", "error": str(exc)}

    logger.info("Removed %d orphan vectors", removed)
    return {"status": "ok", "removed": removed}
