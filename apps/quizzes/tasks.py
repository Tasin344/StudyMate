"""Celery tasks of the quizzes app; scheduled by ``CELERY_BEAT_SCHEDULE``
(settings_parts/learning.py).  ``manage.py prune_review_receipts`` runs the
same code inline."""

from celery import shared_task

from . import reviews


@shared_task(name="quizzes.prune_review_receipts", ignore_result=True)
def prune_review_receipts() -> int:
    """Delete offline-review receipts older than ``REVIEW_RECEIPT_RETENTION_DAYS``."""
    return reviews.prune_review_receipts()
