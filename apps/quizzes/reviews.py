"""Recording flashcard reviews, live or replayed from a device's offline queue."""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from datetime import datetime, timedelta

from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.core.models import UsageEvent

from .models import Flashcard, ReviewReceipt

#: Ids the client generates for each review (a UUID in practice).
CLIENT_REVIEW_ID_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9_.:-]{7,63}$"
CLIENT_REVIEW_ID_RE = re.compile(CLIENT_REVIEW_ID_PATTERN)

#: An offline review older than this is scheduled as if it happened this long ago.
MAX_OFFLINE_AGE = timedelta(days=30)

#: Receipts deleted per statement when pruning (keeps each delete short).
PRUNE_BATCH_SIZE = 1000

logger = logging.getLogger("studymate.quizzes")


@dataclass(frozen=True)
class ReviewResult:
    card: Flashcard
    duplicate: bool


def review_time(reviewed_at: datetime | None, card: Flashcard, now: datetime) -> datetime:
    """When to schedule from: the device's review time, clamped to (last review, now]."""
    if reviewed_at is None:
        return now
    if timezone.is_naive(reviewed_at):
        reviewed_at = timezone.make_aware(reviewed_at)
    floor = now - MAX_OFFLINE_AGE
    if card.last_reviewed_at and card.last_reviewed_at > floor:
        floor = card.last_reviewed_at
    return min(max(reviewed_at, floor), now)


def record_review(
    user,
    card: Flashcard,
    *,
    quality: int | None = None,
    rating: str | None = None,
    was_correct: bool | None = None,
    client_review_id: str = "",
    reviewed_at: datetime | None = None,
) -> ReviewResult:
    """Apply one review to ``card`` (owned by ``user``) unless its client id was already applied."""
    now = timezone.now()
    when = review_time(reviewed_at, card, now)
    with transaction.atomic():
        if client_review_id:
            try:
                with transaction.atomic():
                    ReviewReceipt.objects.create(
                        user=user,
                        card=card,
                        client_review_id=client_review_id,
                        quality=quality,
                        reviewed_at=when,
                    )
            except IntegrityError:
                card.refresh_from_db()
                return ReviewResult(card=card, duplicate=True)

        card.schedule(was_correct, rating=rating, quality=quality, now=when)

        UsageEvent.objects.create(
            user=user,
            course_id=card.deck.course_id,
            event_type=UsageEvent.EventType.FLASHCARD_REVIEWED,
            description=f"Reviewed a flashcard in '{card.deck.title}'",
        )

    from apps.learner.services import flashcard_reviewed

    flashcard_reviewed(user, card, quality=quality, rating=rating, was_correct=was_correct, when=when)
    return ReviewResult(card=card, duplicate=False)


def prune_review_receipts(
    *, now: datetime | None = None, days: int | None = None, dry_run: bool = False,
    batch_size: int = PRUNE_BATCH_SIZE,
) -> int:
    """Delete receipts older than ``days`` (``REVIEW_RECEIPT_RETENTION_DAYS``).

    A receipt only has to outlive the client's retries of the same review, so
    old ones are dead weight.  Returns how many were (or, with ``dry_run``,
    would be) deleted.
    """
    if days is None:
        days = settings.REVIEW_RECEIPT_RETENTION_DAYS
    cutoff = (now or timezone.now()) - timedelta(days=max(1, int(days)))
    stale = ReviewReceipt.objects.filter(created_at__lt=cutoff)
    if dry_run:
        return stale.count()
    deleted = 0
    while True:
        ids = list(stale.order_by().values_list("pk", flat=True)[:batch_size])
        if not ids:
            break
        deleted += ReviewReceipt.objects.filter(pk__in=ids).delete()[0]
    if deleted:
        logger.info("Pruned %d review receipt(s) older than %s.", deleted, cutoff.isoformat())
    return deleted
