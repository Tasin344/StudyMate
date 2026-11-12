"""Flashcard decks and cards, scheduled with SM-2 (see ``apps.quizzes.scheduling``)."""

from __future__ import annotations

import uuid
from contextlib import nullcontext
from datetime import timedelta

from django.conf import settings
from django.db import models, transaction
from django.utils import timezone

from ..scheduling import SM2State, quality_for, sm2


class FlashcardDeck(models.Model):
    """A set of flashcards generated from a course's material."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="flashcard_decks",
    )
    course = models.ForeignKey(
        "courses.Course",
        on_delete=models.CASCADE,
        related_name="flashcard_decks",
    )
    title = models.CharField(max_length=255)
    description = models.TextField(blank=True)
    source_documents = models.ManyToManyField(
        "documents.Document",
        blank=True,
        related_name="flashcard_decks",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["user", "course", "-created_at"])]

    def __str__(self) -> str:
        return self.title

    def save(self, *args, **kwargs):
        if not self.title:
            self.title = "Flashcards"
        super().save(*args, **kwargs)

    @property
    def card_count(self) -> int:
        return self.cards.count()

    @property
    def due_count(self) -> int:
        return self.cards.filter(next_review_at__lte=timezone.now()).count()


class Flashcard(models.Model):
    """A single question/answer card."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    deck = models.ForeignKey(FlashcardDeck, on_delete=models.CASCADE, related_name="cards")
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="flashcards",
    )
    front = models.TextField(help_text="Question / prompt side.")
    back = models.TextField(help_text="Answer side.")
    topic = models.CharField(max_length=100, blank=True, db_index=True)
    source_document = models.ForeignKey(
        "documents.Document",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="flashcards",
    )
    source_page = models.PositiveIntegerField(null=True, blank=True)

    repetitions = models.PositiveIntegerField(default=0)
    interval_days = models.PositiveIntegerField(default=0)
    ease_factor = models.FloatField(default=2.5)
    lapses = models.PositiveIntegerField(default=0)
    last_reviewed_at = models.DateTimeField(null=True, blank=True)
    next_review_at = models.DateTimeField(default=timezone.now)
    created_at = models.DateTimeField(auto_now_add=True)

    #: Fields a review changes.
    SCHEDULE_FIELDS = ("repetitions", "interval_days", "ease_factor", "lapses", "last_reviewed_at", "next_review_at")

    class Meta:
        ordering = ["created_at"]
        indexes = [models.Index(fields=["deck"]), models.Index(fields=["user", "next_review_at"])]

    def __str__(self) -> str:
        return self.front[:60]

    # -- spaced repetition ---------------------------------------------
    def schedule(self, was_correct=None, *, rating=None, quality=None, now=None) -> None:
        """Apply one review (SM-2): a quality grade (0-5), a rating or a plain right/wrong."""
        self.schedule_sm2(quality_for(quality=quality, rating=rating, was_correct=was_correct), now=now)

    def schedule_sm2(self, quality, now=None) -> None:
        """Apply SM-2 with a quality grade (0-5), reviewed at ``now``.

        A saved card is updated under a row lock, so two concurrent reviews
        cannot both start from the same prior state.
        """
        now = now or timezone.now()
        quality = quality_for(quality=quality)
        saved = not self._state.adding
        with transaction.atomic() if saved else nullcontext():
            card = Flashcard.objects.select_for_update().get(pk=self.pk) if saved else self
            state = sm2(
                SM2State(
                    repetitions=card.repetitions,
                    interval_days=card.interval_days,
                    ease_factor=card.ease_factor,
                    lapses=card.lapses,
                ),
                quality,
            )
            self.repetitions = state.repetitions
            self.interval_days = state.interval_days
            self.ease_factor = state.ease_factor
            self.lapses = state.lapses
            self.last_reviewed_at = now
            self.next_review_at = now + timedelta(days=state.interval_days)
            if saved:
                self.save(update_fields=list(self.SCHEDULE_FIELDS))

    @property
    def is_due(self) -> bool:
        return self.next_review_at <= timezone.now()

    @property
    def source_citation(self) -> str:
        if self.source_document_id and self.source_page:
            label = "Slide" if self.source_document.file_type == "pptx" else "Page"
            return f"{self.source_document.title} · {label} {self.source_page}"
        return ""


class ReviewReceipt(models.Model):
    """A flashcard review the client tagged with its own id.

    Reviews made offline are queued on the device and replayed when it is
    back online; a replay (or a retried request) carries the same
    ``client_review_id`` and is then ignored instead of being applied twice.
    """

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="flashcard_review_receipts",
    )
    card = models.ForeignKey(
        Flashcard,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="review_receipts",
    )
    client_review_id = models.CharField(max_length=64)
    quality = models.PositiveSmallIntegerField(null=True, blank=True)
    reviewed_at = models.DateTimeField(help_text="When the review happened on the device (clamped).")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(fields=["user", "client_review_id"], name="quizzes_review_receipt_unique"),
        ]

    def __str__(self) -> str:
        return f"{self.user} · {self.client_review_id}"
