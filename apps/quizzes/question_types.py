"""Question types: the generated mix and answer normalisation.

Shared by the quiz generator (which asks the model for a mix of types), the
local fallback provider (which builds the same mix deterministically) and
the grader.
"""

from __future__ import annotations

from dataclasses import dataclass

from django.conf import settings

MCQ = "mcq"
TRUE_FALSE = "true_false"
SHORT_ANSWER = "short_answer"
QUESTION_TYPES = (MCQ, TRUE_FALSE, SHORT_ANSWER)

#: Options of every true/false question, in this order.
TRUE_FALSE_OPTIONS = ["True", "False"]

_TRUE_WORDS = {"true", "t", "yes", "y", "correct", "right"}
_FALSE_WORDS = {"false", "f", "no", "n", "incorrect", "wrong"}


@dataclass(frozen=True)
class QuestionMix:
    """How many questions of each type a quiz of ``total`` questions gets."""

    mcq: int
    true_false: int
    short_answer: int

    @property
    def total(self) -> int:
        return self.mcq + self.true_false + self.short_answer

    @property
    def is_mixed(self) -> bool:
        return bool(self.true_false or self.short_answer)

    def as_dict(self) -> dict:
        return {MCQ: self.mcq, TRUE_FALSE: self.true_false, SHORT_ANSWER: self.short_answer}


def question_mix(count: int) -> QuestionMix:
    """The default mix for a quiz of ``count`` questions.

    Mostly multiple choice, about ``QUIZ_TRUE_FALSE_RATIO`` true/false and
    one short answer (two from ten questions up, capped by
    ``QUIZ_MAX_SHORT_ANSWERS``).  Quizzes below ``QUIZ_MIXED_TYPES_MIN_COUNT``
    stay multiple choice only.
    """
    count = max(0, int(count))
    if count < max(1, settings.QUIZ_MIXED_TYPES_MIN_COUNT):
        return QuestionMix(mcq=count, true_false=0, short_answer=0)

    max_short = max(0, settings.QUIZ_MAX_SHORT_ANSWERS)
    short = min(max_short, 1 if count < 10 else 2)
    ratio = min(max(settings.QUIZ_TRUE_FALSE_RATIO, 0.0), 0.5)
    true_false = max(1, round(count * ratio)) if ratio > 0 else 0
    # Multiple choice always stays the largest group.
    while true_false and count - short - true_false < (count + 1) // 2:
        true_false -= 1
    return QuestionMix(mcq=count - short - true_false, true_false=true_false, short_answer=short)


def true_false_index(value) -> int | None:
    """Map an answer to a true/false question onto its option index.

    Accepts the option index (0 = True, 1 = False), a boolean or a word
    such as ``"true"``/``"no"``.  Anything else is ``None``.
    """
    if isinstance(value, bool):
        return 0 if value else 1
    if isinstance(value, int):
        return value if value in (0, 1) else None
    if isinstance(value, str):
        word = value.strip().lower().rstrip(".")
        if word in _TRUE_WORDS:
            return 0
        if word in _FALSE_WORDS:
            return 1
        if word in {"0", "1"}:
            return int(word)
    return None
