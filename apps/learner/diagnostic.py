"""The starting check: a first-day quiz across a course's main topics.

On the first day a course has a concept map but the student has answered
nothing, so every learner feature (the map's mastery, the exam forecast's
marks at risk, the watch plan, root-cause diagnosis) starts empty. The check
asks one question on the central idea of each main topic and links each
question to its concept; the normal quiz pipeline then turns the answers into
mastery evidence (BKT), so all of them have a starting point five minutes in.
"""

from __future__ import annotations

import logging
import re

from django.conf import settings
from django.db import transaction

from apps.ai_engine.exceptions import AIEngineError
from apps.ai_engine.generation import GenerationService

from .models import Concept, MasteryEvent, QuestionConcept

logger = logging.getLogger(__name__)

#: Fewer topics than this: no check (a map of two concepts is not worth one).
MIN_CONCEPTS = 3
#: About how long one question takes, for "about 3 minutes".
SECONDS_PER_QUESTION = 22


class NothingToCheck(Exception):
    """No question could be written or found for the course's topics."""


def _count() -> int:
    return int(getattr(settings, "DIAGNOSTIC_QUESTIONS", 8))


def pick_concepts(course, count: int | None = None) -> list[Concept]:
    """The course's most important concepts, in the order the material introduces them."""
    count = count or _count()
    top = list(Concept.objects.filter(course=course).order_by("-importance", "order", "pk")[:count])
    return sorted(top, key=lambda c: (c.order, c.pk))


def _latest_quiz(user, course):
    from apps.quizzes.models import Quiz

    return Quiz.objects.filter(user=user, course=course, source=Quiz.Source.DIAGNOSTIC).order_by("-created_at").first()


def status(user, course) -> dict:
    """``{state, quiz, questions, minutes, concepts}``.

    ``state``: ``unavailable`` (too few topics), ``ready``, ``started`` (created,
    not submitted), ``done`` (submitted) or ``practised`` (the student already
    has answers in this course: the check is optional).
    """
    from apps.quizzes.models import QuizAttempt

    concepts = Concept.objects.filter(course=course).count()
    questions = min(_count(), concepts)
    quiz = _latest_quiz(user, course)
    if concepts < MIN_CONCEPTS:
        state = "unavailable"
    elif quiz is not None and QuizAttempt.objects.filter(quiz=quiz, user=user).exists():
        state = "done"
    elif quiz is not None:
        state = "started"
    elif MasteryEvent.objects.filter(user=user, course=course).exists():
        state = "practised"
    else:
        state = "ready"
    return {
        "state": state,
        "quiz": str(quiz.pk) if quiz is not None else None,
        "questions": quiz.questions.count() if quiz is not None else questions,
        "minutes": max(1, round(questions * SECONDS_PER_QUESTION / 60)),
        "concepts": concepts,
    }


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").casefold()).strip()


def _concept_for(item: dict, concepts: list[Concept]) -> Concept | None:
    """The concept a question is about: its topic tag, else the concept its text names (most specific)."""
    topic = _norm(item.get("topic", ""))
    for concept in concepts:
        if topic and topic in {_norm(concept.name), *(_norm(a) for a in (concept.aliases or []))}:
            return concept
    text = _norm(" ".join([item.get("text", ""), " ".join(item.get("options") or []), item.get("explanation", "")]))
    named = [c for c in concepts if re.search(rf"(?<!\w){re.escape(_norm(c.name))}(?!\w)", text)]
    return max(named, key=lambda c: len(c.name)) if named else None


def _generated(user, course, concepts: list[Concept]) -> list[dict]:
    """One model call for all the topics (empty when the model is unavailable or over quota)."""
    from apps.core.models import UsageEvent
    from apps.core.usage import GENERATION, QuotaExceeded, enforce_quota, record_ai_usage, track_ai_usage

    try:
        enforce_quota(user, GENERATION)
    except QuotaExceeded:
        return []
    try:
        with track_ai_usage() as collector:
            output = GenerationService().generate_diagnostic_quiz(
                user_id=str(user.pk), course_id=str(course.pk), topics=[c.name for c in concepts], count=len(concepts),
            )
    except AIEngineError as exc:
        logger.info("Starting check for course %s: no generated questions (%s)", course.pk, exc)
        return []
    record_ai_usage(user, UsageEvent.EventType.QUIZ_GENERATED, collector=collector, course=course,
                    description=f"Starting check of {course.code}"[:255],
                    metadata={"feature": "diagnostic", "concepts": [c.pk for c in concepts]})
    return [
        {"question_type": q.question_type, "text": q.question, "options": q.options, "correct_index": q.correct_index,
         "answer_text": q.answer_text, "rubric": "\n".join(q.rubric), "explanation": q.explanation,
         "topic": q.topic, "source_document_id": None, "source_page": q.source_page}
        for q in output.questions[: len(concepts) + 2]
    ]


def _own_questions(user, course, concepts: list[Concept]) -> list[tuple[dict, Concept]]:
    """One of the student's existing questions per concept (when the model cannot write new ones)."""
    from apps.quizzes.models import Quiz

    from .services import _copy

    found = []
    for concept in concepts:
        link = (QuestionConcept.objects.filter(concept=concept, question__quiz__user=user, question__quiz__course=course)
                .exclude(question__quiz__source=Quiz.Source.DIAGNOSTIC)
                .select_related("question").order_by("-weight", "-question__quiz__created_at").first())
        if link is not None:
            found.append((_copy(link.question), concept))
    return found


def create(user, course):
    """The student's check for ``course`` (the one already started, or a new one); raises NothingToCheck."""
    from apps.quizzes.models import Question, QuizAttempt, Quiz

    started = _latest_quiz(user, course)
    if started is not None and not QuizAttempt.objects.filter(quiz=started, user=user).exists():
        return started
    concepts = pick_concepts(course)
    if len(concepts) < MIN_CONCEPTS:
        raise NothingToCheck()
    everything = list(Concept.objects.filter(course=course))
    pairs = [(item, _concept_for(item, concepts) or _concept_for(item, everything))
             for item in _generated(user, course, concepts)]
    if not pairs:
        pairs = _own_questions(user, course, concepts)
    if not pairs:
        raise NothingToCheck()
    with transaction.atomic():
        quiz = Quiz.objects.create(
            user=user, course=course, title=f"{course.code} · starting check"[:255],
            description=f"One question on each main topic of {course.code}: your concept map starts from the answers."[:500],
            difficulty=Quiz.Difficulty.MEDIUM, source=Quiz.Source.DIAGNOSTIC,
            topic_tags=[c.name[:100] for c in concepts],
        )
        rows = Question.objects.bulk_create([
            Question(quiz=quiz, order=order, points=1.0,
                     **{**item, "topic": (concept.name if concept else item.get("topic") or "")[:100]})
            for order, (item, concept) in enumerate(pairs)
        ])
        QuestionConcept.objects.bulk_create(
            [QuestionConcept(question=row, concept=concept, weight=1.0)
             for row, (_, concept) in zip(rows, pairs) if concept is not None],
            ignore_conflicts=True,
        )
    unlinked = [row for row, (_, concept) in zip(rows, pairs) if concept is None]
    if unlinked:
        from .linking import link_items

        link_items(course, questions=unlinked, flashcards=[])
    return quiz
