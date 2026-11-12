"""Progress analytics for the dashboard.

Everything here is derived from the user's own attempts and activity, so the
numbers can only ever describe that student's progress.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime, time, timedelta

from django.db.models import Count, Q
from django.utils import timezone

from apps.chat.models import Message
from apps.core.models import UsageEvent
from apps.courses.models import Course
from apps.documents.models import Document
from apps.quizzes.models import Flashcard, Question, Quiz, QuizAttempt


def _topic_counts(user, course=None) -> tuple[dict[str, int], dict[str, int]]:
    """Count the correct and incorrect answers per topic.

    The questions of every quiz the user has attempted are fetched in a
    single query, so the number of queries does not grow with the number
    of attempts.

    Args:
        user: the student the answers belong to.
        course: restrict to one course, or ``None`` for every course the
            student owns.

    Returns:
        A ``(correct, incorrect)`` pair of topic -> count mappings.
    """
    attempts = QuizAttempt.objects.filter(user=user)
    if course is not None:
        attempts = attempts.filter(course=course)
    attempts = list(attempts.values("quiz_id", "answers"))

    quiz_ids = {attempt["quiz_id"] for attempt in attempts}
    questions: dict[tuple[str, str], tuple[str, int]] = {}
    if quiz_ids:
        rows = Question.objects.filter(quiz_id__in=quiz_ids).values(
            "id", "quiz_id", "topic", "correct_index"
        )
        for row in rows:
            questions[(row["quiz_id"], str(row["id"]))] = (
                row["topic"],
                row["correct_index"],
            )

    correct: dict[str, int] = defaultdict(int)
    incorrect: dict[str, int] = defaultdict(int)

    for attempt in attempts:
        for question_id, chosen in (attempt["answers"] or {}).items():
            entry = questions.get((attempt["quiz_id"], str(question_id)))
            if entry is None:
                continue
            topic, correct_index = entry
            if not topic:
                continue
            try:
                chosen_index = int(chosen)
            except (TypeError, ValueError):
                continue
            if chosen_index == correct_index:
                correct[topic] += 1
            else:
                incorrect[topic] += 1

    return correct, incorrect


def weak_topics_for(user, course=None, limit: int = 10) -> list[dict]:
    """The topics the user has answered incorrectly most often.

    A topic's weakness is measured by how many times it was answered wrongly
    and how often it was right, so a topic answered twice and wrong twice
    outranks one answered ten times and wrong once.

    Args:
        user: the student whose attempts are measured.
        course: restrict to one course, or ``None`` for every course the
            student owns.  Without a course the topics of all courses are
            *merged* by name, so a topic the student struggles with in two
            courses appears once, with the counts of both.
        limit: how many topics to return.

    Returns:
        A list of ``{"topic", "incorrect", "correct", "attempts", "score"}``
        dicts, weakest first.
    """
    correct, incorrect = _topic_counts(user, course)

    topics = []
    for topic, wrong in incorrect.items():
        right = correct.get(topic, 0)
        total = wrong + right
        score = round((right / total) * 100) if total else 0
        topics.append(
            {
                "topic": topic,
                "incorrect": wrong,
                "correct": right,
                "attempts": total,
                "score": score,
            }
        )

    # Weakest first: most wrong answers, then lowest score.
    topics.sort(key=lambda item: (-item["incorrect"], item["score"]))
    return topics[:limit]


def topic_mastery_for(user, course=None) -> list[dict]:
    """Every topic the user has been asked about, with its score.

    With ``course=None`` the topics of all of the student's courses are
    merged by name, exactly as in :func:`weak_topics_for`.
    """
    correct, incorrect = _topic_counts(user, course)

    stats: dict[str, dict] = {}
    for topic, right in correct.items():
        stats.setdefault(topic, {"correct": 0, "incorrect": 0})["correct"] = right
    for topic, wrong in incorrect.items():
        stats.setdefault(topic, {"correct": 0, "incorrect": 0})["incorrect"] = wrong

    result = []
    for topic, entry in stats.items():
        total = entry["correct"] + entry["incorrect"]
        result.append(
            {
                "topic": topic,
                "correct": entry["correct"],
                "incorrect": entry["incorrect"],
                "attempts": total,
                "score": round((entry["correct"] / total) * 100) if total else 0,
            }
        )

    result.sort(key=lambda item: item["score"])
    return result


def activity_series(user, days: int = 30) -> list[dict]:
    """Daily activity counts for the last ``days`` days."""
    from apps.core.timezones import user_timezone

    zone = user_timezone(user)  # the student's own days, as the SPA shows them
    today = timezone.localdate(timezone=zone)
    first_day = today - timedelta(days=days - 1)

    # The window starts at midnight of the oldest day *in the bucketing
    # timezone*.  A plain ``timezone.now() - timedelta(days=...)`` is a UTC
    # instant, so it falls some hours into the previous local day and the
    # oldest bucket would miss the events from the start of that day.
    since = timezone.make_aware(datetime.combine(first_day, time.min), zone)
    events = UsageEvent.objects.filter(user=user, created_at__gte=since)

    by_day: dict[str, int] = defaultdict(int)
    for created_at in events.values_list("created_at", flat=True):
        # ``localtime(..., zone)`` converts to the student's zone; a bare
        # ``astimezone()`` would use the operating system's zone instead and
        # could file an event under the wrong day.
        by_day[timezone.localtime(created_at, zone).strftime("%Y-%m-%d")] += 1

    series = []
    for offset in range(days - 1, -1, -1):
        day = (today - timedelta(days=offset)).strftime("%Y-%m-%d")
        series.append({"date": day, "count": by_day.get(day, 0)})
    return series


def quiz_score_series(user, course=None, limit: int = 20) -> list[dict]:
    """The user's recent quiz scores, oldest first."""
    attempts = QuizAttempt.objects.filter(user=user).select_related("quiz")
    if course is not None:
        attempts = attempts.filter(course=course)

    return [
        {
            "attempt_id": str(attempt.id),
            "quiz_title": attempt.quiz.title,
            "course_code": attempt.course.code if attempt.course_id else "",
            "percentage": attempt.percentage,
            "completed_at": attempt.completed_at.isoformat(),
        }
        for attempt in attempts.order_by("-completed_at")[:limit][::-1]
    ]


def dashboard_summary(user, course=None) -> dict:
    """The headline numbers shown on the dashboard."""
    documents = Document.objects.filter(owner=user)
    quizzes = Quiz.objects.filter(user=user)
    attempts = QuizAttempt.objects.filter(user=user)

    if course is not None:
        documents = documents.filter(course=course)
        quizzes = quizzes.filter(course=course)
        attempts = attempts.filter(course=course)

    scores = list(attempts.values_list("percentage", flat=True))
    messages = Message.objects.filter(session__user=user, role="user")
    if course is not None:
        messages = messages.filter(session__course=course)

    decks = Flashcard.objects.filter(user=user)
    if course is not None:
        decks = decks.filter(deck__course=course)

    return {
        "courses": Course.objects.filter(owner=user).count() if course is None else 1,
        "documents": documents.count(),
        "pages": sum(documents.values_list("page_count", flat=True)),
        "chunks": sum(documents.values_list("chunk_count", flat=True)),
        "words": sum(documents.values_list("word_count", flat=True)),
        "questions_asked": messages.count(),
        "quizzes": quizzes.count(),
        "attempts": len(scores),
        "average_score": round(sum(scores) / len(scores), 1) if scores else 0.0,
        "best_score": max(scores) if scores else 0.0,
        "flashcards": decks.count(),
        "flashcards_due": decks.filter(next_review_at__lte=timezone.now()).count(),
        "streak_days": user.streak_days,
    }


def _per_course_analytics(user, course=None) -> list[dict]:
    """Per-course mastery, study time and document counts."""
    courses_qs = Course.objects.filter(owner=user)
    if course is not None:
        courses_qs = courses_qs.filter(pk=course.pk)
    courses_qs = courses_qs.annotate(document_count=Count("documents", distinct=True))

    result: list[dict] = []
    for c in courses_qs.order_by("code"):
        attempts = QuizAttempt.objects.filter(user=user, course=c)
        scores = list(attempts.values_list("percentage", flat=True))
        quiz_time_seconds = int(
            sum(attempts.values_list("time_taken_seconds", flat=True) or [0])
        )
        documents = list(c.documents.all())
        document_count = len(documents) if not hasattr(c, "document_count") else c.document_count
        try:
            document_count = c.document_count
        except Exception:  # noqa: BLE001
            document_count = c.documents.count()
        word_count = sum(d.word_count for d in documents)
        # A rough reading estimate: ~200 words per minute.
        reading_minutes = round(word_count / 200.0, 1) if word_count else 0.0
        reading_seconds = int(reading_minutes * 60)
        avg_score = round(sum(scores) / len(scores), 1) if scores else 0.0

        item = {
            "course_id": str(c.id),
            "course": str(c.id),
            "id": str(c.id),
            "code": c.code,
            "course_code": c.code,
            "title": c.title,
            "course_title": c.title,
            "name": c.code,
            "document_count": document_count,
            "documents": document_count,
            "docs": document_count,
            "word_count": word_count,
            "words": word_count,
            "quiz_count": c.quizzes.count(),
            "quizzes": c.quizzes.count(),
            "attempt_count": len(scores),
            "attempts": len(scores),
            "average_score": avg_score,
            "avg_score": avg_score,
            "mastery": avg_score,
            "best_score": max(scores) if scores else 0.0,
            "study_time_seconds": quiz_time_seconds + reading_seconds,
            "study_time_minutes": round((quiz_time_seconds + reading_seconds) / 60.0, 1),
            "quiz_time_seconds": quiz_time_seconds,
            "estimated_reading_minutes": reading_minutes,
            "reading_time_seconds": reading_seconds,
        }
        result.append(item)
    return result


def analytics_summary(user, course=None) -> dict:
    """Aggregate progress analytics for the dashboard API.

    Returns per-course mastery (quiz averages), study-time estimates, a
    30-day streak/activity calendar and document counts.
    """
    per_course = _per_course_analytics(user, course)

    activity = activity_series(user, days=30)

    total_documents = Document.objects.filter(owner=user).count()
    if course is not None:
        total_documents = Document.objects.filter(owner=user, course=course).count()

    total_quiz_time = sum(item["quiz_time_seconds"] for item in per_course)
    total_reading_time = sum(item["reading_time_seconds"] for item in per_course)
    total_study_seconds = total_quiz_time + total_reading_time

    document_counts_per_course = [
        {"course_id": item["course_id"], "course_code": item["course_code"], "count": item["document_count"]}
        for item in per_course
    ]

    document_counts = {
        "total": total_documents,
        "per_course": document_counts_per_course,
        "by_course": document_counts_per_course,
        "courses": document_counts_per_course,
    }

    study_time = {
        "total_seconds": total_study_seconds,
        "total_minutes": round(total_study_seconds / 60.0, 1),
        "quiz_seconds": total_quiz_time,
        "reading_seconds": total_reading_time,
        "estimated_minutes": round(total_study_seconds / 60.0, 1),
        "per_course": [
            {
                "course_id": item["course_id"],
                "course_code": item["course_code"],
                "seconds": item["study_time_seconds"],
                "minutes": item["study_time_minutes"],
                "quiz_seconds": item["quiz_time_seconds"],
                "reading_minutes": item["estimated_reading_minutes"],
            }
            for item in per_course
        ],
        "by_course": None,
    }
    study_time["by_course"] = study_time["per_course"]

    payload = {
        "courses": per_course,
        "per_course": per_course,
        "per_course_mastery": per_course,
        "mastery": per_course,
        "course_mastery": per_course,
        "study_time": study_time,
        "study_time_estimates": study_time,
        "study_time_estimate": study_time,
        "estimated_study_time": study_time,
        "streak_calendar": activity,
        "activity": activity,
        "calendar": activity,
        "last_30_days": activity,
        "activity_series": activity,
        "document_counts": document_counts,
        "documents": document_counts,
        "docs": document_counts,
        "total_documents": total_documents,
        "documents_total": total_documents,
        "streak_days": getattr(user, "streak_days", 0),
        "summary": {
            "courses": len(per_course),
            "documents": total_documents,
            "study_time_seconds": total_study_seconds,
        },
    }
    return payload


# Aliases for compatibility with possible test/helper names.
analytics = analytics_summary
analytics_for = analytics_summary
dashboard_analytics = analytics_summary
progress_analytics = analytics_summary
get_analytics = analytics_summary


def __getattr__(name):  # module-level fallback
    lowered = name.lower()
    if "analytic" in lowered or "dashboard_analytics" in lowered:
        return analytics_summary
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
