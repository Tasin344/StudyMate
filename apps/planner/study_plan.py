"""Exam-prep plan generator.

Builds a day-by-day schedule from today until the exam:

* Topics come from the course material (documents' key terms, flashcard and
  quiz-question topics) and from the student's own mistakes (topics answered
  wrongly in quiz attempts), which weigh more so they are studied first and
  repeated more often.
* Every topic goes through *read -> practice quiz -> flashcard review*, in a
  staggered pipeline: the day a new topic is read, the previous one is
  quizzed and the one before that reviewed, so recall is spaced out.
* Spare time repeats the weakest topics; the last one or two days before the
  exam are a full review (flashcards, a mock exam with the tutor, mixed quiz).
* Each day gets ``daily_minutes`` split into ~30 minute sessions.

Everything is a pure function of its inputs (topics are sorted, no
randomness, ``today`` is passed in), so regenerating with the same data and
date gives the same plan.  Completed sessions are kept on regeneration and
are not scheduled again.
"""
from __future__ import annotations

import datetime as dt
import itertools
import logging
from dataclasses import dataclass

from django.db import transaction
from django.utils import timezone

from apps.core.timezones import user_timezone, user_today

from .models import StudyPlan, StudySession

logger = logging.getLogger(__name__)

READ, QUIZ, REVIEW, PRACTICE = (
    StudySession.Kind.READ.value, StudySession.Kind.QUIZ.value,
    StudySession.Kind.REVIEW.value, StudySession.Kind.PRACTICE.value,
)
SLOT_TARGET = 30          # minutes per session, roughly
MAX_SLOTS = 8             # sessions per day at most
MIN_SESSION = 10          # shorter remainders are not scheduled
MAX_TOPICS = 60
MAX_TOPIC_LEN = 100
KEY_TERMS_PER_DOCUMENT = 8
MISTAKE_WEIGHT = 2.0      # per wrong answer, vs 1.0 for appearing in material
CONCEPT_WEIGHT = 3.0      # x (1 - mastery) for each concept of the course's concept map
MAX_DAYS = 366


@dataclass(frozen=True)
class SessionSpec:
    date: dt.date
    order: int
    kind: str
    topic: str
    duration_minutes: int


@dataclass(frozen=True)
class DoneWork:
    """A finished session: its time counts against that day's budget and its
    (kind, topic) is not scheduled again."""

    date: dt.date
    kind: str
    topic: str
    minutes: int
    order: int = 0


def local_today(user=None) -> dt.date:
    """Today for ``user`` in their own time zone (site zone without a user).

    Patched in tests to freeze the date.
    """
    if user is None:
        return timezone.localdate()
    return user_today(user)


def split_minutes(total: int) -> list[int]:
    """Split a day's budget into near-equal sessions of about 30 minutes."""
    if total < MIN_SESSION:
        return []
    count = max(1, min(MAX_SLOTS, (total + SLOT_TARGET // 2) // SLOT_TARGET))
    base, extra = divmod(total, count)
    return [base + (1 if i < extra else 0) for i in range(count)]


def _clean(name) -> str:
    if isinstance(name, dict):
        name = name.get("term") or name.get("name") or ""
    return " ".join(str(name or "").split())[:MAX_TOPIC_LEN]


def rank_topics(weighted) -> list[tuple[str, float]]:
    """Merge case-insensitive duplicates and order by weight, then name."""
    merged: dict[str, list] = {}
    for name, weight in weighted:
        name = _clean(name)
        if len(name) < 2:
            continue
        key = name.casefold()
        if key in merged:
            merged[key][1] += weight
        else:
            merged[key] = [name, float(weight)]
    ranked = sorted(merged.items(), key=lambda kv: (-kv[1][1], kv[0]))
    return [(name, weight) for _, (name, weight) in ranked][:MAX_TOPICS]


def collect_topics(user, course=None) -> list[tuple[str, float]]:
    """Weighted study topics of ``user`` for ``course`` (all courses if None)."""
    from apps.documents.models import Document
    from apps.quizzes.models import Flashcard, Question, QuizAttempt

    scope = {"course": course} if course is not None else {}
    weighted: list[tuple[str, float]] = []
    titles: list[tuple[str, float]] = []
    documents = (
        Document.objects.filter(owner=user, status=Document.Status.READY, **scope)
        .order_by("created_at", "id").values_list("title", "key_terms")
    )
    for title, key_terms in documents:
        terms = key_terms if isinstance(key_terms, list) else []
        weighted += [(term, 1.0) for term in terms[:KEY_TERMS_PER_DOCUMENT]]
        titles.append((title, 1.0))
    card_scope = {"deck__course": course} if course is not None else {}
    weighted += [(t, 1.0) for t in Flashcard.objects.filter(user=user, **card_scope)
                 .exclude(topic="").values_list("topic", flat=True).distinct().order_by("topic")]
    question_scope = {"quiz__course": course} if course is not None else {}
    weighted += [(t, 1.0) for t in Question.objects.filter(quiz__user=user, **question_scope)
                 .exclude(topic="").values_list("topic", flat=True).distinct().order_by("topic")]
    for wrong in QuizAttempt.objects.filter(user=user, **scope).order_by("completed_at", "id").values_list(
        "incorrect_topics", flat=True
    ):
        if isinstance(wrong, list):
            weighted += [(t, MISTAKE_WEIGHT) for t in wrong]
    # The learner model: concepts the student has not mastered yet come first.
    from apps.learner.services import mastery_for

    weighted += [(name, CONCEPT_WEIGHT * (1.0 - p)) for name, p in sorted(mastery_for(user, course).items())]
    # The past-paper forecast: concepts likely to cost marks in the exam weigh more.
    from django.conf import settings

    from apps.learner.forecast import exam_weights

    weighted += [(name, settings.FORECAST_PLAN_WEIGHT * risk) for name, risk in exam_weights(user, course)]
    topics = rank_topics(weighted) or rank_topics(titles)
    if not topics:
        topics = [(_clean(course.title) if course is not None else "Course material", 1.0)]
    return topics


def _pipeline(topics: list[str]) -> list[tuple[str, str]]:
    """read T(k), quiz T(k-1), review T(k-2) for k = 0, 1, ..."""
    sequence = []
    for k in range(len(topics) + 2):
        if k < len(topics):
            sequence.append((READ, topics[k]))
        if 0 <= k - 1 < len(topics):
            sequence.append((QUIZ, topics[k - 1]))
        if 0 <= k - 2 < len(topics):
            sequence.append((REVIEW, topics[k - 2]))
    return sequence


def _trim(sequence: list[tuple[str, str]], slots: int) -> list[tuple[str, str]]:
    """Shorten to ``slots`` by dropping reviews, then quizzes, of the
    lowest-ranked topics (they sit at the end of the pipeline) - so every
    topic is still read at least once."""
    sequence = list(sequence)
    for kind in (REVIEW, QUIZ):
        i = len(sequence) - 1
        while len(sequence) > slots and i >= 0:
            if sequence[i][0] == kind:
                sequence.pop(i)
            i -= 1
    return sequence[:slots]


def _learning_sequence(topics: list[str], slots: int, done: set[tuple[str, str]]) -> list[tuple[str, str]]:
    if slots <= 0 or not topics:
        return []
    # Room to read every topic: cover them all.  Otherwise keep the
    # highest-ranked topics that get the full read -> quiz -> review.
    fits = len(topics) if slots >= len(topics) else max(1, slots // 3)
    first_pass = [item for item in _pipeline(topics[:fits]) if (item[0], item[1].casefold()) not in done]
    sequence = _trim(first_pass, slots)
    # Spare time: repeat the weakest topics, alternating quiz and tutor practice.
    for round_no in itertools.count():
        if len(sequence) >= slots:
            break
        practice_kind = QUIZ if round_no % 2 == 0 else PRACTICE
        for topic in topics[:fits]:
            sequence += [(practice_kind, topic), (REVIEW, topic)]
    return sequence[:slots]


def _review_items(topics: list[str]) -> list[tuple[str, str]]:
    weak = ", ".join(topics[:3])
    return [
        (REVIEW, "Full review: flashcards on all topics"),
        (PRACTICE, f"Mock exam with the tutor: {weak}"[:200]),
        (QUIZ, "Mixed quiz: all topics"),
    ]


def build_schedule(
    *, topics, start: dt.date, exam_date: dt.date, daily_minutes: int, done: list[DoneWork]
) -> list[SessionSpec]:
    """The sessions to add from ``start`` up to the day before the exam."""
    if exam_date < start:
        return []
    span = (exam_date - start).days
    days = [start] if span == 0 else [start + dt.timedelta(days=i) for i in range(min(span, MAX_DAYS))]
    names = [name for name, _ in rank_topics(topics)] or ["Course material"]
    review_days = 2 if len(days) >= 5 else 1
    learning_days, final_days = days[:-review_days], days[-review_days:]

    done_minutes: dict[dt.date, int] = {}
    first_order: dict[dt.date, int] = {}  # new sessions go after kept ones
    for work in done:
        done_minutes[work.date] = done_minutes.get(work.date, 0) + work.minutes
        first_order[work.date] = max(first_order.get(work.date, 0), work.order + 1)
    done_items = {(w.kind, w.topic.casefold()) for w in done}

    def slots_for(day):
        return split_minutes(max(0, daily_minutes - done_minutes.get(day, 0)))

    learning_slots = {day: slots_for(day) for day in learning_days}
    sequence = iter(_learning_sequence(names, sum(len(s) for s in learning_slots.values()), done_items))
    specs: list[SessionSpec] = []
    for day in learning_days:
        for i, minutes in enumerate(learning_slots[day]):
            item = next(sequence, None)
            if item is None:
                break
            specs.append(SessionSpec(day, first_order.get(day, 0) + i, item[0], item[1], minutes))
    review_cycle = _review_items(names)
    for day in final_days:
        for i, minutes in enumerate(slots_for(day)):
            kind, topic = review_cycle[i % len(review_cycle)]
            specs.append(SessionSpec(day, first_order.get(day, 0) + i, kind, topic, minutes))
    return specs


class PlanExpired(Exception):
    """The exam date has passed; there is nothing left to schedule."""


def sync_exam_date(plan: StudyPlan) -> None:
    """Follow the linked exam deadline if it was moved."""
    if plan.exam_id and plan.exam is not None:
        plan.exam_date = timezone.localtime(plan.exam.due_at, user_timezone(plan.user)).date()


def regenerate_plan(plan: StudyPlan, today: dt.date | None = None) -> list[StudySession]:
    """Replace the plan's open sessions from ``today`` on; keep finished ones."""
    today = today or local_today(plan.user)
    sync_exam_date(plan)
    if plan.exam_date < today:
        raise PlanExpired("The exam date has passed.")
    with transaction.atomic():
        locked = StudyPlan.objects.select_for_update().get(pk=plan.pk)
        locked.sessions.filter(done=False, date__gte=today).delete()
        done = [
            DoneWork(s.date, s.kind, s.topic, s.duration_minutes, s.order)
            for s in locked.sessions.filter(done=True).order_by("date", "order")
        ]
        # Sessions of past days that were skipped stay as they are.
        past_open = locked.sessions.filter(done=False, date__lt=today).count()
        specs = build_schedule(
            topics=collect_topics(plan.user, plan.course), start=max(today, plan.start_date),
            exam_date=plan.exam_date, daily_minutes=plan.daily_minutes, done=done,
        )
        sessions = StudySession.objects.bulk_create([
            StudySession(plan=plan, date=s.date, order=s.order, kind=s.kind, topic=s.topic,
                         duration_minutes=s.duration_minutes, course=plan.course)
            for s in specs
        ])
        plan.save()  # bumps updated_at, which stamps the calendar events
    logger.info("Study plan %s regenerated: %d sessions (%d done kept, %d past open)",
                plan.pk, len(sessions), len(done), past_open)
    return sessions
