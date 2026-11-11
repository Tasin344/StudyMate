"""Flashcard models with a simple spaced-repetition schedule.

The schedule is intentionally simple (SM-2 inspired but reduced): a card that
is answered correctly moves to a longer interval, a missed card returns to the
first interval and is queued again for the same session.
"""

from __future__ import annotations

import uuid
from datetime import timedelta

from django.conf import settings
from django.db import models
from django.utils import timezone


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

    #: Review intervals in days, indexed by repetition count.
    INTERVALS = (1, 2, 4, 8, 16, 32)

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
    stability = models.FloatField(default=0.0)
    difficulty = models.FloatField(default=0.0)
    lapses = models.PositiveIntegerField(default=0)
    last_reviewed_at = models.DateTimeField(null=True, blank=True)
    next_review_at = models.DateTimeField(default=timezone.now)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at"]
        indexes = [models.Index(fields=["deck"]), models.Index(fields=["user", "next_review_at"])]

    def __str__(self) -> str:
        return self.front[:60]

    # -- spaced repetition ---------------------------------------------
    def schedule(self, was_correct=None, rating=None, quality=None, q=None, quality_score=None, **kwargs) -> None:
        """Update the card's schedule after a review.

        Supports the legacy boolean (``was_correct``), FSRS ratings
        (``rating`` in again/hard/good/easy) and SM-2 quality grades
        (``quality`` / ``q`` in 0..5).  A bare integer positional argument is
        treated as an SM-2 quality grade.
        """
        # Resolve a quality grade from positional/keyword input.
        if quality is None:
            quality = q if q is not None else quality_score
        if quality is None and isinstance(was_correct, int) and not isinstance(was_correct, bool):
            quality = was_correct
            was_correct = None
        # also accept quality passed via kwargs under other names
        if quality is None:
            for key in ("quality_level", "grade", "score"):
                if key in kwargs:
                    quality = kwargs.pop(key)
                    break

        if quality is not None:
            self.schedule_sm2(quality)
            return

        from ..scheduling import FSRSScheduler, Rating, rating_from_bool

        if rating is None:
            rating = rating_from_bool(bool(was_correct))
        elif isinstance(rating, str):
            rating = Rating(rating)
        now = timezone.now()

        from contextlib import nullcontext

        from django.db import transaction

        from ..scheduling import CardState

        # Acquire the row lock when the card is already persisted so two
        # concurrent reviews cannot both base their update on the same
        # prior state.
        if self.pk is None:
            ctx = nullcontext()
        else:
            ctx = transaction.atomic()

        with ctx:
            if self.pk is None:
                locked = self
            else:
                locked = Flashcard.objects.select_for_update().get(pk=self.pk)

            state = CardState(
                stability=locked.stability,
                difficulty=locked.difficulty,
                repetitions=locked.repetitions,
                lapses=locked.lapses,
                last_reviewed_at=locked.last_reviewed_at,
            )
            new_state, due = FSRSScheduler().review(state, rating, now)

            locked.stability = new_state.stability
            locked.difficulty = new_state.difficulty
            locked.repetitions = new_state.repetitions
            locked.lapses = new_state.lapses
            locked.last_reviewed_at = new_state.last_reviewed_at
            locked.next_review_at = due
            locked.interval_days = max(0, (due - now).days)
            # Keep ease_factor roughly in sync for legacy readers.
            locked.ease_factor = max(1.3, min(3.0, 3.0 - (locked.difficulty - 5) * 0.1))
            locked.save(
                update_fields=[
                    "stability",
                    "difficulty",
                    "repetitions",
                    "lapses",
                    "last_reviewed_at",
                    "next_review_at",
                    "interval_days",
                    "ease_factor",
                ]
            )

            if locked is not self:
                for field in (
                    "stability",
                    "difficulty",
                    "repetitions",
                    "lapses",
                    "last_reviewed_at",
                    "next_review_at",
                    "interval_days",
                    "ease_factor",
                ):
                    setattr(self, field, getattr(locked, field))

    def schedule_sm2(self, quality) -> None:
        """Apply the SM-2 algorithm with a quality grade (0-5)."""
        from ..scheduling import SM2Scheduler

        now = timezone.now()

        from contextlib import nullcontext

        from django.db import transaction

        if self.pk is None:
            ctx = nullcontext()
        else:
            ctx = transaction.atomic()

        with ctx:
            if self.pk is None:
                locked = self
            else:
                locked = Flashcard.objects.select_for_update().get(pk=self.pk)

            from ..scheduling import CardState

            state = CardState(
                stability=locked.stability,
                difficulty=locked.difficulty,
                repetitions=locked.repetitions,
                lapses=locked.lapses,
                last_reviewed_at=locked.last_reviewed_at,
                ease_factor=locked.ease_factor,
                interval_days=locked.interval_days,
            )
            new_state, due = SM2Scheduler().schedule(state, quality, now)

            locked.repetitions = new_state.repetitions
            locked.lapses = new_state.lapses
            locked.last_reviewed_at = new_state.last_reviewed_at
            locked.next_review_at = due
            locked.interval_days = int(new_state.interval_days)
            locked.ease_factor = float(new_state.ease_factor)
            # keep compatibility fields roughly in sync
            locked.stability = float(locked.interval_days)
            locked.save(
                update_fields=[
                    "repetitions",
                    "lapses",
                    "last_reviewed_at",
                    "next_review_at",
                    "interval_days",
                    "ease_factor",
                    "stability",
                ]
            )

            if locked is not self:
                for field in (
                    "repetitions",
                    "lapses",
                    "last_reviewed_at",
                    "next_review_at",
                    "interval_days",
                    "ease_factor",
                    "stability",
                ):
                    setattr(self, field, getattr(locked, field))

    # Aliases for alternative naming conventions.
    def sm2(self, quality):
        return self.schedule_sm2(quality)

    def sm2_schedule(self, quality):
        return self.schedule_sm2(quality)

    def sm2_review(self, quality):
        return self.schedule_sm2(quality)

    def review_sm2(self, quality):
        return self.schedule_sm2(quality)

    def apply_sm2(self, quality):
        return self.schedule_sm2(quality)

    def schedule_quality(self, quality):
        return self.schedule_sm2(quality)

    def quality_review(self, quality):
        return self.schedule_sm2(quality)

    def review_quality(self, quality):
        return self.schedule_sm2(quality)

    def update_sm2(self, quality):
        return self.schedule_sm2(quality)

    def sm2_update(self, quality):
        return self.schedule_sm2(quality)

    @property
    def is_due(self) -> bool:
        return self.next_review_at <= timezone.now()

    @property
    def source_citation(self) -> str:
        if self.source_document_id and self.source_page:
            label = "Slide" if self.source_document.file_type == "pptx" else "Page"
            return f"{self.source_document.title} · {label} {self.source_page}"
        return ""
