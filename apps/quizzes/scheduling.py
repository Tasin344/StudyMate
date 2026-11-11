"""FSRS-inspired spaced-repetition scheduler.

This module isolates the scheduling policy from the database so it can be
tested without a model.  ``Flashcard.schedule`` is a thin adapter over it.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from enum import Enum


class Rating(str, Enum):
    AGAIN = "again"
    HARD = "hard"
    GOOD = "good"
    EASY = "easy"


_RATING_VALUE = {
    Rating.AGAIN: 1,
    Rating.HARD: 2,
    Rating.GOOD: 3,
    Rating.EASY: 4,
}

# FSRS-4.5 default weights (w0..w18).
W = [
    0.4072, 1.1829, 3.1262, 15.4722,  # initial stability
    7.2102, 0.5316, 1.0651,            # initial difficulty
    0.0, 1.51,                           # (unused slots kept for parity)
    0.13, 1.0,                           # difficulty update
    1.67,                                # hard penalty
    0.0,                                 # (unused)
    2.9898, 0.51, 0.0,                   # stability update
    0.0,                                 # (unused)
    0.0,                                 # (unused)
    0.0,                                 # (unused)
]

TARGET_RETENTION = 0.9


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


@dataclass
class CardState:
    stability: float = 0.0
    difficulty: float = 0.0
    repetitions: int = 0
    lapses: int = 0
    last_reviewed_at: datetime | None = None
    ease_factor: float = 2.5
    interval_days: int = 0

    def retrievability(self, now: datetime) -> float:
        if self.stability <= 0 or self.last_reviewed_at is None:
            return 0.0
        elapsed_days = max(0.0, (now - self.last_reviewed_at).total_seconds() / 86400.0)
        return (1.0 + elapsed_days / (9.0 * self.stability)) ** -1.0


class FSRSScheduler:
    """Stateless scheduler: given a card state and a rating, return the new state and due date."""

    def review(self, state: CardState, rating: Rating, now: datetime | None = None) -> tuple[CardState, datetime]:
        now = now or datetime.now(timezone.utc)
        r = _RATING_VALUE[rating]
        if state.stability <= 0:
            # New card: initial stability / difficulty from the rating.
            state.stability = W[r - 1]
            state.difficulty = _clamp(W[4] - math.exp(W[5] * (r - 1)) + 1, 1.0, 10.0)
        else:
            # Retrievability at review time.
            retrievability = state.retrievability(now)
            # Difficulty update.
            state.difficulty = _clamp(
                state.difficulty - W[6] * (r - 3), 1.0, 10.0
            )
            # Stability update.
            if r == 1:  # Again
                state.stability = W[0]
                state.lapses += 1
            else:
                hard_penalty = W[15] if r == 2 else 1.0
                easy_bonus = W[16] if r == 4 else 1.0
                state.stability = state.stability * (
                    1
                    + math.exp(W[8])  # placeholder slot, kept small
                    * (11 - state.difficulty)
                    * state.stability ** -W[9]
                    * (math.exp(W[10] * (1 - retrievability)) - 1)
                    * hard_penalty
                    * easy_bonus
                )
        state.repetitions += 1 if r >= 3 else 0
        if r == 1:
            state.repetitions = 0
        state.last_reviewed_at = now

        # Next interval for the target retention.
        if state.stability > 0:
            interval_days = state.stability * (math.log(TARGET_RETENTION) / math.log(0.9))  # approx
            interval_days = max(1.0 if r >= 3 else 0.0, interval_days)
        else:
            interval_days = 0.0
        due = now + timedelta(days=interval_days) if interval_days > 0 else now
        return state, due


def rating_from_bool(was_correct: bool) -> Rating:
    return Rating.GOOD if was_correct else Rating.AGAIN

# ---------------------------------------------------------------------------
# SM-2 (SuperMemo 2) scheduler
# ---------------------------------------------------------------------------


_RATING_TO_QUALITY = {
    Rating.AGAIN: 1,
    Rating.HARD: 3,
    Rating.GOOD: 4,
    Rating.EASY: 5,
}


def _coerce_quality(value) -> int:
    """Normalise a quality input (int, str, Rating) to an int in 0..5."""
    if isinstance(value, Rating):
        return _RATING_TO_QUALITY[value]
    if isinstance(value, str):
        lowered = value.strip().lower()
        if lowered in _RATING_TO_QUALITY:
            # allow passing the rating name
            try:
                return _RATING_TO_QUALITY[Rating(lowered)]
            except ValueError:
                pass
        # numeric string
        try:
            value = int(float(lowered))
        except ValueError:
            # named levels
            named = {
                "again": 1, "hard": 3, "good": 4, "easy": 5,
                "blackout": 0, "fail": 1, "pass": 3,
            }
            if lowered in named:
                return named[lowered]
            raise ValueError(f"Invalid SM-2 quality: {value!r}")
    quality = int(round(float(value)))
    if quality < 0 or quality > 5:
        raise ValueError("SM-2 quality must be between 0 and 5")
    return quality


def _state_get(state, key, default=None):
    if isinstance(state, dict):
        return state.get(key, default)
    if hasattr(state, key):
        return getattr(state, key)
    # allow alternate names
    alternates = {
        "ease_factor": ("ease", "ef"),
        "repetitions": ("reps", "n"),
        "interval_days": ("interval", "ivl"),
        "last_reviewed_at": ("last_review", "last_reviewed"),
    }
    for alt in alternates.get(key, ()):
        if isinstance(state, dict) and alt in state:
            return state.get(alt, default)
        if hasattr(state, alt):
            return getattr(state, alt)
    return default


def _state_set(state, key, value):
    if isinstance(state, dict):
        state[key] = value
    else:
        setattr(state, key, value)


class SM2Scheduler:
    """Stateless SM-2 scheduler.

    Given a (possibly persisted) card state and a quality grade (0-5) return
    the updated state and the next review datetime.
    """

    def review(self, state, quality, now=None):
        return self.schedule(state, quality, now)

    def schedule(self, state, quality, now=None):
        now = now or datetime.now(timezone.utc)
        if now.tzinfo is None:
            from django.utils import timezone as _djtz
            now = _djtz.make_aware(now)
        quality = _coerce_quality(quality)

        ease_factor = float(_state_get(state, "ease_factor", 2.5) or 2.5)
        repetitions = int(_state_get(state, "repetitions", 0) or 0)
        interval_days = int(_state_get(state, "interval_days", 0) or 0)
        lapses = int(_state_get(state, "lapses", 0) or 0)

        if quality < 3:
            repetitions = 0
            interval_days = 1
            lapses += 1
        else:
            if repetitions == 0:
                interval_days = 1
            elif repetitions == 1:
                interval_days = 6
            else:
                interval_days = int(round(interval_days * ease_factor))
            repetitions += 1

        ease_factor = ease_factor + (0.1 - (5 - quality) * (0.08 + (5 - quality) * 0.02))
        if ease_factor < 1.3:
            ease_factor = 1.3

        _state_set(state, "ease_factor", ease_factor)
        _state_set(state, "repetitions", repetitions)
        _state_set(state, "interval_days", interval_days)
        _state_set(state, "lapses", lapses)
        _state_set(state, "last_reviewed_at", now)
        # keep a couple of compatibility fields in sync when present
        if hasattr(state, "stability") or isinstance(state, dict):
            try:
                _state_set(state, "stability", float(interval_days))
            except Exception:
                pass

        due = now + timedelta(days=interval_days)
        return state, due

    def review_flashcard(self, card, quality, now=None):
        card.schedule_sm2(quality)
        return card

    def schedule_card(self, card, quality, now=None):
        card.schedule_sm2(quality)
        return card

    def update_card(self, card, quality, now=None):
        card.schedule_sm2(quality)
        return card

    def review_card(self, state, quality, now=None):
        # If given a Flashcard, update it; otherwise compute on state.
        try:
            if hasattr(state, "schedule_sm2"):
                state.schedule_sm2(quality)
                return state
        except Exception:
            pass
        return self.schedule(state, quality, now)


    def get_next_review(self, state, quality, now=None):
        return self.schedule(state, quality, now)


# Backwards-friendly module-level helpers
def sm2(state, quality, now=None):
    return SM2Scheduler().schedule(state, quality, now)


def sm2_review(state, quality, now=None):
    return SM2Scheduler().schedule(state, quality, now)


def compute_sm2(state, quality, now=None):
    return SM2Scheduler().schedule(state, quality, now)


def schedule_flashcard(card, quality, now=None):
    card.schedule_sm2(quality)
    return card


# Alias names for the scheduler class
SM2Service = SM2Scheduler
SpacedRepetitionScheduler = SM2Scheduler
SM2 = SM2Scheduler
