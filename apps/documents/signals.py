"""Signal receivers for the documents app.

The uploaded file lives in the private upload root, which nothing else
prunes, so a deleted document would leave its file behind for ever.  The
``post_delete`` receiver removes it through the storage API, so the file
goes away no matter which view deleted the row: the API endpoint, the
server-rendered page, or a course deletion that cascades to the documents.
"""

from __future__ import annotations

import logging

from django.db import transaction
from django.db.models.signals import post_delete, post_init, post_save
from django.dispatch import receiver

from apps.ai_engine.vector_store import VectorStore

from .models import Document

logger = logging.getLogger("studymate.documents")


@receiver(post_delete, sender=Document)
def delete_document_file(sender, instance: Document, **kwargs) -> None:
    """Remove the uploaded file from storage when its row is deleted.

    ``save=False`` keeps the receiver from writing the row back: the
    instance is already gone by the time ``post_delete`` fires.
    """
    if not instance.file:
        return

    def _cleanup() -> None:
        try:
            instance.file.delete(save=False)
        except Exception as exc:  # noqa: BLE001 - a missing file must not break the delete
            logger.warning(
                "Could not delete the file of document %s: %s", instance.pk, exc
            )

    transaction.on_commit(_cleanup)


@receiver(post_delete, sender=Document)
def delete_document_vectors(sender, instance: Document, **kwargs) -> None:
    """Remove a document's vectors when its row is deleted.

    Covers deletions that bypass the API (admin, shell, cascades) so
    ChromaDB does not keep stale vectors until the periodic cleanup.
    """
    if getattr(instance, "_vectors_removed", False):
        return
    # The id is read now: Django clears the primary key of every deleted
    # instance before the commit callbacks run, so a callback that asked the
    # instance would delete the vectors of document "None" and leave these.
    # The row is gone, so there is no ``embedded`` flag left to clear.
    document_id = str(instance.pk)

    def _remove() -> None:
        try:
            VectorStore().delete_document(document_id)
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "Could not remove vectors for document %s: %s", document_id, exc
            )

    transaction.on_commit(_remove)


# -- ownership tags --------------------------------------------------------
# Every vector carries its document's owner and course, and the tutor's
# search is filtered by them. When a document changes hands (the admin, a
# data migration through the ORM) the tags must follow, or the material
# becomes invisible to its owner and every question is answered "not found".


@receiver(post_init, sender=Document)
def remember_document_scope(sender, instance: Document, **kwargs) -> None:
    instance._vector_scope = (instance.owner_id, instance.course_id)


@receiver(post_save, sender=Document)
def retag_moved_document_vectors(sender, instance: Document, created: bool, **kwargs) -> None:
    scope = (instance.owner_id, instance.course_id)
    previous = getattr(instance, "_vector_scope", scope)
    instance._vector_scope = scope
    if created or previous == scope:
        return
    document_id, user_id, course_id = str(instance.pk), str(instance.owner_id), str(instance.course_id)

    def _retag() -> None:
        try:
            changed = VectorStore().retag_document(document_id, user_id=user_id, course_id=course_id)
        except Exception as exc:  # noqa: BLE001 - vector_status --repair fixes it later
            logger.warning("Could not re-tag the vectors of document %s: %s", document_id, exc)
            return
        if changed:
            logger.info("Re-tagged %s vectors of document %s (new owner/course).", changed, document_id)

    transaction.on_commit(_retag)

