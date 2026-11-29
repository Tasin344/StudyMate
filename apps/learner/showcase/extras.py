"""Extras for the live demo: planner items and classmates on the BIO 101 leaderboard.

``manage.py seed_showcase`` adds these after :func:`apps.learner.showcase.seed.seed`
(``--no-extras`` skips them); ``seed_e2e`` does not, so the e2e boards stay small.

* Planner: an exam, a quiz and assignments for the course, due in the coming days, so
  the planner shows a real week instead of empty columns.
* Classmates: a few demo students (unusable passwords, ``@showcase.studymate.test``
  emails, username prefix ``showcase_mate_``), each with their OWN ``BIO 101`` course and
  a copy of a showcase quiz taken earlier this week - the leaderboard groups courses by
  code, so they share the showcase student's course board. They are deliberately not
  class-mode members of the showcase course: the learner model refits its parameters on
  every answer in a course, and their answers would move the showcase student's mastery
  and break the demo story. They are demo data - say so in a demo.

Everything is idempotent: running it again changes nothing; ``--reset`` rebuilds the
course, which removes its planner items; the classmates keep their own courses.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.db import transaction
from django.utils import timezone

MATE_PREFIX = "showcase_mate_"


@dataclass(frozen=True)
class Mate:
    slug: str
    full_name: str
    #: (quiz title, number of questions answered correctly, hours after Monday 00:00)
    attempts: tuple[tuple[str, int, int], ...]


QUIZ_1 = "Lecture 1 quiz - Light and pigments"
QUIZ_2 = "Lecture 2 quiz - The light-dependent reactions"

#: Spread so the showcase student lands mid-table rather than first or last.
MATES = (
    Mate("farzana", "Farzana Akter", ((QUIZ_1, 8, 9), (QUIZ_2, 6, 30))),
    Mate("tanvir", "Tanvir Hasan", ((QUIZ_1, 7, 11), (QUIZ_2, 5, 34))),
    Mate("sadia", "Sadia Rahman", ((QUIZ_1, 6, 14),)),
    Mate("imran", "Imran Hossain", ((QUIZ_2, 4, 20),)),
    Mate("mehjabin", "Mehjabin Chowdhury", ((QUIZ_1, 3, 26),)),
)

#: (title, kind, due in days, hour)
DEADLINES = (
    ("BIO 101 midterm", "exam", 10, 10),
    ("Calvin cycle class quiz", "quiz", 5, 11),
)

#: (title, status, due in days or None, grade or None, description)
ASSIGNMENTS = (
    ("Lab report: leaf pigment chromatography", "in_progress", 3, None,
     "Write up the paper chromatography practical: Rf values and what each band is."),
    ("Problem set 2: light-dependent reactions", "todo", 7, None,
     "Questions 1-8 on photosystems, the electron transport chain and photolysis."),
    ("Revise Lecture 3: the Calvin cycle", "todo", 4, None,
     "Fixation, reduction and regeneration of RuBP - then take the Lecture 3 quiz."),
    ("Problem set 1: light and pigments", "graded", -6, 18,
     "Absorption spectra and the action spectrum of photosynthesis."),
)


#: The showcase student's own practice this week (the history is dated days back, often before
#: Monday): a check on Lecture 1, whose concepts are mastered and sit BELOW the root-cause story
#: (light reactions -> Calvin cycle), so the demo's diagnosis does not move. 6 of 8 right = 60 points.
WEEKLY_CHECK = ("Lecture 1 quiz - Weekly check", QUIZ_1, 6)


def ensure_extras(user, course, log=print) -> dict:
    """Add the planner items, the classmates and this week's practice for ``user``'s showcase ``course``."""
    planned = ensure_planner(user, course)
    mates = ensure_classmates(user, course)
    week = ensure_this_week(user, course)
    log(f"Extras: {planned} planner items added, {mates} classmates on the {course.code} leaderboard, "
        f"this week's check {'taken' if week else 'already there'}.")
    return {"planner": planned, "classmates": mates, "this_week": week}


def ensure_this_week(user, course) -> bool:
    """Give the showcase student a place on this week's board (once per week)."""
    from apps.quizzes.groups import week_start
    from apps.quizzes.models import QuizAttempt

    from .seed import QUIZZES, _create_quiz, _take_quiz

    if QuizAttempt.objects.filter(user=user, course=course, completed_at__gte=week_start()).exists():
        return False
    title, source, correct = WEEKLY_CHECK
    documents = {d.title: d for d in course.documents.all()}
    quiz = _create_quiz(user, course, title, QUIZZES[source], documents)
    chosen = [0 if i < correct else 1 for i in range(quiz.questions.count())]
    _take_quiz(user, quiz, chosen, timezone.now() - timedelta(hours=2))
    return True


def _due(days: int, hour: int):
    local = timezone.localtime() + timedelta(days=days)
    return local.replace(hour=hour, minute=0, second=0, microsecond=0)


def ensure_planner(user, course) -> int:
    from apps.planner.models import Assignment, Deadline

    added = 0
    with transaction.atomic():
        for title, kind, days, hour in DEADLINES:
            _, created = Deadline.objects.get_or_create(
                user=user, course=course, title=title, defaults={"kind": kind, "due_at": _due(days, hour)},
            )
            added += created
        for title, status, days, grade, description in ASSIGNMENTS:
            _, created = Assignment.objects.get_or_create(
                user=user, course=course, title=title,
                defaults={"status": status, "due_at": _due(days, 23) if days is not None else None,
                          "grade": grade, "max_grade": 20 if grade is not None else 100, "description": description},
            )
            added += created
    return added


def ensure_classmates(user, course) -> int:
    """Create the demo classmates (once) and give each their week of quiz results."""
    from apps.courses.models import Course
    from apps.quizzes.groups import week_start
    from apps.quizzes.models import QuizAttempt

    from .seed import QUIZZES, _create_quiz, _take_quiz

    User = get_user_model()
    monday = week_start()
    now = timezone.now()
    made = 0
    for mate in MATES:
        username = f"{MATE_PREFIX}{mate.slug}"
        with transaction.atomic():
            student, created = User.objects.get_or_create(
                username=username,
                defaults={"email": f"{username}@showcase.studymate.test", "full_name": mate.full_name,
                          "institution": "BUBT"},
            )
            if created:
                student.set_unusable_password()
                student.terms_accepted_at = student.onboarding_dismissed_at = now
                student.save()
            own, _ = Course.objects.get_or_create(
                owner=student, code=course.code,
                defaults={"title": course.title, "description": course.description, "color": course.color},
            )
        if QuizAttempt.objects.filter(user=student, course=own).exists():
            continue
        for title, correct, hours in mate.attempts:
            quiz = _create_quiz(student, own, title, QUIZZES[title], {})
            count = quiz.questions.count()
            # ``_take_quiz`` picks by "correct first" index: 0 = right, 1 = a wrong option.
            chosen = [0 if i < correct else 1 for i in range(count)]
            # Earlier this week, never in the future (early on a Monday: a few minutes ago).
            when = min(monday + timedelta(hours=hours), now - timedelta(minutes=5 * (len(MATES) - made)))
            _take_quiz(student, quiz, chosen, when)
        made += 1
    return Course.objects.filter(owner__username__startswith=MATE_PREFIX, code=course.code).count()
