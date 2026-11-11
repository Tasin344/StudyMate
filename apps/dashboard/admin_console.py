"""The numbers behind the admin console.

The Django admin is the right tool for editing one record.  It is the
wrong tool for the question an administrator actually asks first: *how is
this platform doing right now?*  This module answers that question with
counts and trends, and the view turns them into one page.

Every query here reads the whole platform, so the module is only used by
the admin console - never by a student's view.  The view is responsible
for checking that the visitor is an administrator.
"""

from __future__ import annotations

from datetime import timedelta

from django.contrib.auth import get_user_model
from django.db.models import Count, Q, Sum
from django.utils import timezone

from apps.ai_engine.models import GeneratedArtifact
from apps.chat.models import Message
from apps.core.models import UsageEvent
from apps.courses.models import Course
from apps.documents.models import Document
from apps.quizzes.models import Quiz

#: The window the console reports on, and the window before it that the
#: trend is measured against.
WINDOW_DAYS = 7


def _window(days: int = WINDOW_DAYS):
    """Return ``(now, window_start, previous_start)``."""
    now = timezone.now()
    return now, now - timedelta(days=days), now - timedelta(days=2 * days)


def platform_counters(days: int = WINDOW_DAYS) -> list[dict]:
    """The headline numbers of the platform, each with its trend.

    Every entry is a dict rather than a value, because the template needs
    the label, the icon and the trend next to the number.
    """
    user_model = get_user_model()
    _now, window_start, previous_start = _window(days)

    students = user_model.objects.exclude(role=user_model.Role.ADMIN)

    specs = [
        {
            "key": "students",
            "label": "Students",
            "icon": "people",
            "tone": "primary",
            "value": students.count(),
            "recent": students.filter(date_joined__gte=window_start).count(),
            "previous": students.filter(
                date_joined__gte=previous_start, date_joined__lt=window_start
            ).count(),
        },
        {
            "key": "courses",
            "label": "Courses",
            "icon": "journal-bookmark",
            "tone": "teal",
            "value": Course.objects.count(),
            "recent": Course.objects.filter(created_at__gte=window_start).count(),
            "previous": Course.objects.filter(
                created_at__gte=previous_start, created_at__lt=window_start
            ).count(),
        },
        {
            "key": "documents",
            "label": "Sources",
            "icon": "file-earmark-text",
            "tone": "sky",
            "value": Document.objects.count(),
            "recent": Document.objects.filter(created_at__gte=window_start).count(),
            "previous": Document.objects.filter(
                created_at__gte=previous_start, created_at__lt=window_start
            ).count(),
        },
        {
            "key": "questions",
            "label": "Questions asked",
            "icon": "chat-dots",
            "tone": "emerald",
            "value": Message.objects.filter(role=Message.Role.USER).count(),
            "recent": Message.objects.filter(
                role=Message.Role.USER, created_at__gte=window_start
            ).count(),
            "previous": Message.objects.filter(
                role=Message.Role.USER,
                created_at__gte=previous_start,
                created_at__lt=window_start,
            ).count(),
        },
        {
            "key": "quizzes",
            "label": "Quizzes",
            "icon": "patch-question",
            "tone": "amber",
            "value": Quiz.objects.count(),
            "recent": Quiz.objects.filter(created_at__gte=window_start).count(),
            "previous": Quiz.objects.filter(
                created_at__gte=previous_start, created_at__lt=window_start
            ).count(),
        },
        {
            "key": "artifacts",
            "label": "Generated material",
            "icon": "stars",
            "tone": "rose",
            "value": GeneratedArtifact.objects.count(),
            "recent": GeneratedArtifact.objects.filter(
                created_at__gte=window_start
            ).count(),
            "previous": GeneratedArtifact.objects.filter(
                created_at__gte=previous_start, created_at__lt=window_start
            ).count(),
        },
    ]

    for entry in specs:
        entry["delta"] = entry["recent"] - entry["previous"]
        # The template shows the size of the change as well as its
        # direction, and there is no ``abs`` filter in Django.
        entry["delta_abs"] = abs(entry["delta"])

    return specs


def document_pipeline() -> dict:
    """The state of the document pipeline.

    A document that is stuck in ``pending`` or ``processing`` means a
    worker is not running or a job was lost, and a ``failed`` document
    means material a student uploaded is not searchable.  Both are worth
    showing on one screen.
    """
    counts = {
        row["status"]: row["n"]
        for row in Document.objects.values("status").annotate(n=Count("id"))
    }
    total = sum(counts.values())

    # The pages and the chunks are the *sums* over the documents, not the
    # number of rows, so they are added up rather than counted.
    totals = Document.objects.aggregate(
        pages=Sum("page_count"),
        chunks=Sum("chunk_count"),
    )
    ready = counts.get(Document.Status.READY, 0)

    return {
        "total": total,
        "counts": counts,
        "pages": totals["pages"] or 0,
        "chunks": totals["chunks"] or 0,
        "ready": ready,
        "percent_ready": round(ready * 100 / total) if total else 0,
        "in_flight": counts.get(Document.Status.PENDING, 0)
        + counts.get(Document.Status.PROCESSING, 0),
        "failed": counts.get(Document.Status.FAILED, 0),
    }


def failed_documents(limit: int = 8) -> list[Document]:
    """The documents that could not be processed, newest first."""
    return list(
        Document.objects.filter(status=Document.Status.FAILED)
        .select_related("owner", "course")
        .order_by("-updated_at")[:limit]
    )


def stuck_documents(limit: int = 8) -> list[Document]:
    """The documents that are still in the pipeline."""
    return list(
        Document.objects.filter(
            status__in=[Document.Status.PENDING, Document.Status.PROCESSING]
        )
        .select_related("owner", "course")
        .order_by("-updated_at")[:limit]
    )


def top_courses(limit: int = 8) -> list[Course]:
    """The courses with the most material and the most questions."""
    return list(
        Course.objects.annotate(
            document_count=Count("documents", distinct=True),
            session_count=Count("chat_sessions", distinct=True),
            quiz_count=Count("quizzes", distinct=True),
        )
        .select_related("owner")
        .order_by("-document_count", "-quiz_count")[:limit]
    )


def top_students(limit: int = 8) -> list[dict]:
    """The students who used the platform most.

    Two numbers are reported for each of them: the questions they asked in
    all, and the questions they asked in the last week.  The first says
    who is engaged, the second says who is engaged *now*.
    """
    user_model = get_user_model()
    _now, window_start, _previous_start = _window()

    rows = (
        user_model.objects.exclude(role=user_model.Role.ADMIN)
        .annotate(
            questions=Count(
                "chat_sessions__messages",
                filter=Q(chat_sessions__messages__role=Message.Role.USER),
                distinct=True,
            ),
            recent_questions=Count(
                "chat_sessions__messages",
                filter=Q(
                    chat_sessions__messages__role=Message.Role.USER,
                    chat_sessions__messages__created_at__gte=window_start,
                ),
                distinct=True,
            ),
            # The annotation is named ``course_count`` rather than
            # ``courses``, because ``courses`` is the name of the
            # relation itself and Django will not let an annotation
            # shadow a field.
            course_count=Count("courses", distinct=True),
        )
        .filter(questions__gt=0)
        .order_by("-recent_questions", "-questions")[:limit]
    )

    return [
        {
            "user": row,
            "questions": row.questions,
            "recent_questions": row.recent_questions,
            "courses": row.course_count,
            "last_seen": row.last_active_date,
        }
        for row in rows
    ]


def recent_students(limit: int = 6) -> list:
    """The newest accounts, so a new arrival is not invisible."""
    user_model = get_user_model()
    return list(
        user_model.objects.exclude(role=user_model.Role.ADMIN)
        .order_by("-date_joined")[:limit]
    )


def usage_breakdown(days: int = 30, limit: int = 8) -> list[dict]:
    """What the platform was used for in the last month.

    The event types are the raw record of what the application does, so
    the breakdown tells an administrator which features are actually
    being used and which are not.
    """
    _now, window_start, _previous_start = _window(days)

    rows = (
        UsageEvent.objects.filter(created_at__gte=window_start)
        .values("event_type")
        .annotate(n=Count("id"))
        .order_by("-n")[:limit]
    )

    labels = dict(UsageEvent.EventType.choices)
    return [
        {
            "event_type": row["event_type"],
            "label": labels.get(row["event_type"], row["event_type"]),
            "count": row["n"],
        }
        for row in rows
    ]


def refusal_rate(days: int = 30) -> dict:
    """How often the tutor refused to answer.

    The refusal is the central anti-hallucination mechanism, so an
    administrator wants to see it: a rate that is very high usually means
    the threshold is wrong for the material, and a rate of zero usually
    means the threshold is not doing its job.
    """
    _now, window_start, _previous_start = _window(days)

    answers = Message.objects.filter(
        role=Message.Role.ASSISTANT, created_at__gte=window_start
    )
    total = answers.count()
    refused = answers.filter(answer_status=Message.AnswerStatus.NOT_FOUND).count()
    web = answers.filter(answer_status=Message.AnswerStatus.WEB_SOURCE).count()

    return {
        "answers": total,
        "refused": refused,
        "web_source": web,
        "percent_refused": round(refused * 100 / total) if total else 0,
    }


def platform_health() -> dict:
    """The state of the pieces the platform runs on.

    The checks are the ones the health endpoint uses, so the console and
    the deployment probe never disagree about whether the platform is
    healthy.
    """
    from apps.core.views import (
        _ai_provider,
        _cache_backend_name,
        _check_cache,
        _check_database,
        _vector_store_state,
    )

    database = _check_database()
    cache = _check_cache()
    vector_store = _vector_store_state()

    checks = [
        {
            "key": "database",
            "label": "Database",
            "state": database,
            "detail": "Relational store",
            "icon": "database",
        },
        {
            "key": "cache",
            "label": "Cache",
            "state": cache,
            "detail": _cache_backend_name(),
            "icon": "lightning-charge",
        },
        {
            "key": "vector_store",
            "label": "Vector store",
            "state": vector_store,
            "detail": "ChromaDB",
            "icon": "diagram-3",
        },
        {
            "key": "ai_provider",
            "label": "AI provider",
            "state": "ok",
            "detail": _ai_provider(),
            "icon": "stars",
        },
    ]

    healthy = all(
        check["state"] in {"ok", "missing", "empty"} for check in checks
    )

    return {"checks": checks, "healthy": healthy}
