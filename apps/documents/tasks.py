"""Celery tasks for the document processing pipeline.

Uploading a file returns immediately; the extraction, chunking and embedding
happen in a background worker so the HTTP request never blocks on the Gemini
API.
"""

from __future__ import annotations

import logging
import random
import threading
from threading import Thread

from celery import shared_task
from django.db import connections

logger = logging.getLogger("studymate.ai")

#: How long to wait before the first retry, in seconds.  Every further
#: attempt doubles it, with a little jitter so that a queue full of
#: documents does not retry in lockstep.
RETRY_BASE_DELAY = 60

#: Scanned PDFs read at the same time in background threads (no worker).
_BACKGROUND_SLOTS = threading.BoundedSemaphore(2)
#: Set in a background reading thread, so its own run is not moved again.
_background = threading.local()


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


def _reads_in_background(task, document) -> bool:
    """Should this run hand the document to a background thread?

    When there is no worker the task runs in the upload request.  A PDF whose
    pages the model must read can take minutes (through Tor), so it is read
    in a thread instead and the request returns with the document still
    ``processing``.  Everything else stays in the request, as before.
    """
    from django.conf import settings

    if not getattr(settings, "OCR_IN_BACKGROUND", False) or getattr(_background, "active", False):
        return False
    if not getattr(task.request, "called_directly", False) or document.file_type != "pdf":
        return False
    try:
        path = document.file.path
    except Exception:  # noqa: BLE001 - remote storage: read in the request
        return False
    from apps.ai_engine.ocr import pdf_needs_reading

    return pdf_needs_reading(path)


def _start_background_reading(document) -> None:
    """Mark the document as processing and read it in a daemon thread after the commit."""
    from django.db import transaction

    document.status = document.Status.PROCESSING
    document.status_message = "Reading the scanned pages..."
    document.progress = 5
    document.save(update_fields=["status", "status_message", "progress", "updated_at"])
    thread = Thread(
        target=_read_in_background, args=(str(document.pk),), name=f"ocr-{str(document.pk)[:8]}", daemon=True,
    )
    transaction.on_commit(thread.start)
    logger.info("Document %s has scanned pages; reading them in the background.", document.pk)


def _read_in_background(document_id: str) -> None:
    with _BACKGROUND_SLOTS:
        _background.active = True
        try:
            process_document_task(document_id)
        except Exception:  # noqa: BLE001 - the task records its own failures
            logger.exception("Background processing of document %s failed", document_id)
        finally:
            _background.active = False
            connections.close_all()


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

    if _reads_in_background(self, document):
        _start_background_reading(document)
        return {"status": "processing", "document_id": document_id}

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
