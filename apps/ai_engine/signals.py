"""Keep the shared BM25 index in step with the documents it covers.

Any saved or deleted ``Document`` (upload, processing steps, rename, delete,
course deletion cascading to its documents) invalidates the BM25 index of
its (owner, course) scope in every worker, once the change commits.
"""

from __future__ import annotations

from django.db.models.signals import post_delete, post_save

from . import bm25


def _invalidate_document_scope(sender, instance, **kwargs) -> None:
    if instance.owner_id is None or instance.course_id is None:
        return
    bm25.invalidate(user_id=instance.owner_id, course_id=instance.course_id)


def connect() -> None:
    from apps.documents.models import Document

    post_save.connect(
        _invalidate_document_scope, sender=Document, dispatch_uid="bm25_document_saved"
    )
    post_delete.connect(
        _invalidate_document_scope, sender=Document, dispatch_uid="bm25_document_deleted"
    )
