"""Signal receivers of the learner app.

Deleting a processed document rebuilds its course's concept map once the
deletion is committed (concepts nobody has practised disappear with their
material).  Processing a document triggers a rebuild from
``apps.documents.tasks`` via ``apps.learner.tasks.on_document_processed``.
"""

from __future__ import annotations

import logging

from django.db import transaction
from django.db.models.signals import post_delete
from django.dispatch import receiver

from apps.documents.models import Document

logger = logging.getLogger("studymate.learner")


def _rebuild_after_commit(course_id) -> None:
    from .tasks import queue_concept_map

    try:
        queue_concept_map(course_id)
    except Exception:  # noqa: BLE001 - never break the deletion
        logger.exception("Could not queue the concept map of course %s after a deletion", course_id)


@receiver(post_delete, sender=Document, dispatch_uid="learner_document_deleted")
def document_deleted(sender, instance, **kwargs):
    if instance.course_id and instance.status == Document.Status.READY:
        course_id = instance.course_id
        transaction.on_commit(lambda: _rebuild_after_commit(course_id))


@receiver(post_delete, sender="learner.PastPaper", dispatch_uid="learner_past_paper_deleted")
def past_paper_deleted(sender, instance, **kwargs):
    """Remove a deleted past paper's file once the deletion is committed."""
    name = instance.file.name if instance.file else ""
    if not name:
        return
    storage = instance.file.storage

    def _remove() -> None:
        try:
            storage.delete(name)
        except Exception:  # noqa: BLE001 - a leftover file must not break the deletion
            logger.warning("Could not delete the past-paper file %s", name, exc_info=True)

    transaction.on_commit(_remove)
