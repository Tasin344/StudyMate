"""Spaced repetition for flashcards: SM-2 (SuperMemo 2), the project's one scheduler.

``sm2()`` is pure (no database), so the policy is tested without models;
``Flashcard.schedule()`` applies it to a card under a row lock.  A review
arrives as an SM-2 quality grade (0-5), a rating (again/hard/good/easy) or a
plain right/wrong answer; ``quality_for()`` maps all three to a quality.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

DEFAULT_EASE = 2.5
MIN_EASE = 1.3
FIRST_INTERVAL_DAYS = 1
SECOND_INTERVAL_DAYS = 6
#: Qualities below this count as a lapse (the card starts over).
PASS_QUALITY = 3


class Rating(str, Enum):
    AGAIN = "again"
    HARD = "hard"
    GOOD = "good"
    EASY = "easy"


RATING_QUALITY = {Rating.AGAIN: 1, Rating.HARD: 3, Rating.GOOD: 4, Rating.EASY: 5}


def quality_for(*, quality=None, rating=None, was_correct=None) -> int:
    """The SM-2 quality (0-5) of a review given as a quality, a rating or right/wrong."""
    if quality is not None:
        value = int(quality)
        if not 0 <= value <= 5:
            raise ValueError("SM-2 quality must be between 0 and 5.")
        return value
    if rating is not None:
        return RATING_QUALITY[Rating(rating)]
    return RATING_QUALITY[Rating.GOOD if was_correct else Rating.AGAIN]


@dataclass(frozen=True)
class SM2State:
    repetitions: int = 0
    interval_days: int = 0
    ease_factor: float = DEFAULT_EASE
    lapses: int = 0


def sm2(state: SM2State, quality: int) -> SM2State:
    """The card's state after one review of the given quality."""
    if quality < PASS_QUALITY:
        repetitions, interval, lapses = 0, FIRST_INTERVAL_DAYS, state.lapses + 1
    else:
        if state.repetitions == 0:
            interval = FIRST_INTERVAL_DAYS
        elif state.repetitions == 1:
            interval = SECOND_INTERVAL_DAYS
        else:
            interval = max(FIRST_INTERVAL_DAYS, round(state.interval_days * state.ease_factor))
        repetitions, lapses = state.repetitions + 1, state.lapses
    miss = 5 - quality
    ease = max(MIN_EASE, state.ease_factor + 0.1 - miss * (0.08 + miss * 0.02))
    return SM2State(repetitions=repetitions, interval_days=interval, ease_factor=ease, lapses=lapses)
