"""A student's quiz history on a course, for fresh quizzes (see apps.ai_engine.quiz_freshness)."""

from __future__ import annotations

from apps.ai_engine.quiz_freshness import HISTORY_QUESTIONS, HISTORY_QUIZZES, QuizHistory

from .models import Question, Quiz


def quiz_history(user, course) -> QuizHistory:
    """What ``user`` has been asked on ``course``: every kind of quiz counts.

    The latest ``HISTORY_QUESTIONS`` questions (stems for the prompt, and
    what new questions are deduplicated against) and the passages of the
    latest ``HISTORY_QUIZZES`` quizzes (for the rotation).  Two queries.
    """
    chunk_lists = list(
        Quiz.objects.filter(user=user, course=course)
        .order_by("-created_at")
        .values_list("source_chunks", flat=True)[:HISTORY_QUIZZES]
    )
    questions = list(
        Question.objects.filter(quiz__user=user, quiz__course=course)
        .order_by("-quiz__created_at", "order")
        .values("question_type", "text", "options", "correct_index")[:HISTORY_QUESTIONS]
    )
    return QuizHistory.build(questions, [chunks if isinstance(chunks, list) else [] for chunks in chunk_lists])
