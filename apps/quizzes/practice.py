"""Practice my mistakes: build a quiz from the questions a student recently missed."""

from __future__ import annotations

import re

from django.conf import settings
from django.db import transaction

from .models import Question, QuestionResponse, Quiz

#: How many recent answers are scanned for mistakes.
SCAN_LIMIT = 2000

_SPACE = re.compile(r"\s+")


def _normalise(text: str) -> str:
    return _SPACE.sub(" ", text or "").strip().casefold()


def question_key(question: Question) -> tuple[str, str, str]:
    """Identity of a question across copies (practice quizzes, imports).

    The answer is part of it: generated quizzes often reuse one stem
    ("Which statement comes from page 2?") for different questions.
    """
    return question.question_type, _normalise(question.text), _normalise(question.correct_answer)


def _is_mistake(response: QuestionResponse) -> bool:
    return not response.is_correct or response.score < settings.QUIZ_SHORT_ANSWER_PASS_SCORE


def latest_mistake_course_id(user):
    """The course of the user's most recent wrong or low-score answer, if any."""
    for response in QuestionResponse.objects.filter(user=user).order_by("-created_at").only(
        "is_correct", "score", "course_id"
    )[:SCAN_LIMIT]:
        if _is_mistake(response):
            return response.course_id
    return None


def mistake_questions(user, course, limit: int) -> list[Question]:
    """The user's questions in ``course`` whose latest answer was wrong or low-scoring.

    Newest first; each question appears once, copies of a question count as
    the same question, and a question answered correctly since is skipped.
    """
    responses = (
        QuestionResponse.objects.filter(user=user, course=course)
        .select_related("question")
        .order_by("-created_at", "-id")[:SCAN_LIMIT]
    )
    seen: set[tuple[str, str, str]] = set()
    picked: list[Question] = []
    for response in responses:
        key = question_key(response.question)
        if key in seen:
            continue
        seen.add(key)
        if _is_mistake(response):
            picked.append(response.question)
            if len(picked) >= limit:
                break
    return picked


def build_practice_quiz(user, course, questions: list[Question]) -> Quiz:
    """A new quiz in ``course`` with copies of ``questions`` (answer keys included)."""
    topics = list(dict.fromkeys(q.topic for q in questions if q.topic))
    with transaction.atomic():
        quiz = Quiz.objects.create(
            user=user,
            course=course,
            title=f"{course.code} · Practice my mistakes",
            description=f"{len(questions)} question{'s' if len(questions) != 1 else ''} you missed recently.",
            difficulty=Quiz.Difficulty.MEDIUM,
            source=Quiz.Source.MISTAKES,
            topic_tags=topics[:12],
        )
        Question.objects.bulk_create(
            [
                Question(
                    quiz=quiz,
                    question_type=q.question_type,
                    text=q.text,
                    options=q.options,
                    correct_index=q.correct_index,
                    answer_text=q.answer_text,
                    rubric=q.rubric,
                    explanation=q.explanation,
                    topic=q.topic,
                    source_document_id=q.source_document_id,
                    source_page=q.source_page,
                    points=q.points or 1.0,
                    order=order,
                )
                for order, q in enumerate(questions)
            ]
        )
        documents = {q.source_document_id for q in questions if q.source_document_id}
        if documents:
            quiz.source_documents.set(documents)
    return quiz
