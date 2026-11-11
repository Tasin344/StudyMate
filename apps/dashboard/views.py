"""Dashboard views: progress, activity charts and weak topics."""

from __future__ import annotations

from functools import wraps

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_http_methods

from apps.ai_engine.models import GeneratedArtifact
from apps.chat.models import ChatSession
from apps.courses.models import Course
from apps.core.navigation import set_breadcrumbs
from apps.quizzes.models import Flashcard

from .analytics import (
    activity_series,
    dashboard_summary,
    quiz_score_series,
    topic_mastery_for,
    weak_topics_for,
)


def invalidate_dashboard(user) -> None:
    """Drop the cached dashboard home payload for a user."""
    from django.core.cache import cache

    uid = getattr(user, "pk", user)
    if uid is None:
        return
    cache.delete(f"dashboard:home:{uid}")


invalidate_dashboard_cache = invalidate_dashboard
clear_dashboard_cache = invalidate_dashboard


def admin_required(view):
    """Only an administrator may open the console.

    A student who finds the address is sent back to their own dashboard
    with a message rather than a bare error, because the console is a
    link they may well have followed from a shared address.
    """

    @wraps(view)
    @login_required
    def wrapper(request, *args, **kwargs):
        if not request.user.is_admin_role:
            messages.warning(
                request, "The admin console is only open to administrators."
            )
            return redirect("dashboard:home")
        return view(request, *args, **kwargs)

    return wrapper


@login_required
def progress_view(request):
    """Detailed analytics: moved off the dashboard to keep it focused."""
    user = request.user
    user.touch_activity()
    set_breadcrumbs(request, ("Progress", reverse("dashboard:progress")))

    summary = dashboard_summary(user)
    weak_topics = weak_topics_for(user, limit=12)
    mastery = topic_mastery_for(user)[:15]
    activity = activity_series(user, days=30)
    scores = quiz_score_series(user, limit=20)
    due_cards = Flashcard.objects.filter(
        user=user, next_review_at__lte=timezone.now()
    ).count()

    return render(
        request,
        "dashboard/progress.html",
        {
            "summary": summary,
            "weak_topics": weak_topics,
            "mastery": mastery,
            "activity": activity,
            "scores": scores,
            "due_cards": due_cards,
        },
    )

from django.core.cache import cache as _cache

@login_required
def dashboard_view(request):
    """The student's progress dashboard."""
    user = request.user
    user.touch_activity()
    set_breadcrumbs(request, ("Dashboard", reverse("dashboard:home")))

    from apps.planner.models import Deadline as _Deadline

    cache_key = f"dashboard:home:{user.id}"
    cached = _cache.get(cache_key)
    if cached is not None:
        course_ids = cached.get("course_ids", [])
        material_ids = cached.get("recent_material_ids", [])
        session_ids = cached.get("recent_session_ids", [])
        deadline_ids = cached.get("upcoming_deadline_ids", [])
        courses = list(
            Course.objects.filter(owner=user, pk__in=course_ids).annotate(
                document_count=Count("documents", distinct=True),
                quiz_count=Count("quizzes", distinct=True),
            ).order_by("-updated_at")
        )
        recent_material = list(
            GeneratedArtifact.objects.filter(user=user, pk__in=material_ids)
            .select_related("course")
            .order_by("-created_at")
        )
        recent_sessions = list(
            ChatSession.objects.filter(user=user, pk__in=session_ids)
            .select_related("course")
            .annotate(
                question_count=Count(
                    "messages", filter=Q(messages__role="user"), distinct=True
                )
            )
            .order_by("-updated_at")
        )
        upcoming_deadlines = list(
            _Deadline.objects.filter(user=user, pk__in=deadline_ids)
            .order_by("due_at")
        )
        summary = cached["summary"]
        due_cards = cached["due_cards"]
    else:
        courses = (
            Course.objects.filter(owner=user)
            .annotate(
                document_count=Count("documents", distinct=True),
                quiz_count=Count("quizzes", distinct=True),
            )
            .order_by("-updated_at")
        )
        summary = dashboard_summary(user)
        due_cards = Flashcard.objects.filter(
            user=user, next_review_at__lte=timezone.now()
        ).count()
        recent_material = GeneratedArtifact.objects.filter(
            user=user
        ).select_related("course").order_by("-created_at")[:4]
        recent_sessions = (
            ChatSession.objects.filter(user=user)
            .select_related("course")
            .annotate(
                question_count=Count(
                    "messages", filter=Q(messages__role="user"), distinct=True
                )
            )
            .order_by("-updated_at")[:3]
        )

        from apps.planner.models import Deadline as _Deadline

        upcoming_deadlines = list(
            _Deadline.objects.filter(user=user, completed=False)
            .order_by("due_at")[:5]
        )

        # Materialise querysets so only primary keys are cached, never hydrated
        # ORM instances (which may not pickle cleanly across processes).
        courses = list(courses)
        recent_material = list(recent_material)
        recent_sessions = list(recent_sessions)

        _cache.set(cache_key, {
            "course_ids": [c.pk for c in courses],
            "recent_material_ids": [m.pk for m in recent_material],
            "recent_session_ids": [s.pk for s in recent_sessions],
            "upcoming_deadline_ids": [d.pk for d in upcoming_deadlines],
            "summary": summary,
            "due_cards": due_cards,
        }, 60)

    return render(
        request,
        "dashboard/home.html",
        {
            "courses": courses,
            "summary": summary,
            "due_cards": due_cards,
            "recent_material": recent_material,
            "recent_sessions": recent_sessions,
            "upcoming_deadlines": upcoming_deadlines,
            "active_course": None,
        },
    )


@login_required
@require_http_methods(["POST"])
def set_active_course_view(request):
    """Remember which course the student is working in.

    The switcher in the top bar posts here.  The course is checked
    against the ones the student owns, so the id cannot be used to reach
    somebody else's course, and the redirect target is checked as well so
    that the form cannot be turned into an open redirect.
    """
    from apps.core.navigation import set_active_course

    course = None
    course_id = (request.POST.get("course") or "").strip()
    if course_id:
        course = Course.objects.filter(pk=course_id, owner=request.user).first()

    set_active_course(request, course)

    target = request.POST.get("next") or ""
    if not target:
        target = reverse("dashboard:home")
    elif not url_has_allowed_host_and_scheme(
        target, allowed_hosts={request.get_host()}, require_https=request.is_secure()
    ):
        target = reverse("dashboard:home")

    return redirect(target)


@login_required
def course_dashboard_view(request, pk):
    """The dashboard scoped to a single course."""
    course = get_object_or_404(Course, pk=pk, owner=request.user)

    # Opening a course makes it the one the student is working in, so the
    # switcher and the material page follow them.
    from apps.core.navigation import set_active_course

    set_active_course(request, course)

    set_breadcrumbs(
        request,
        ("Dashboard", reverse("dashboard:home")),
        (course.code, reverse("dashboard:course", args=[course.id])),
    )

    summary = dashboard_summary(request.user, course)
    weak_topics = weak_topics_for(request.user, course, limit=10)
    mastery = topic_mastery_for(request.user, course)
    activity = activity_series(request.user, days=30)
    scores = quiz_score_series(request.user, course=course, limit=20)

    # The flashcards due for review in *this* course, not across all of
    # them.  A hardcoded zero hid the review queue on the course-scoped
    # dashboard, so the cards looked like they had never been scheduled.
    due_cards = Flashcard.objects.filter(
        user=request.user,
        deck__course=course,
        next_review_at__lte=timezone.now(),
    ).count()

    return render(
        request,
        "dashboard/home.html",
        {
            "courses": (
                Course.objects.filter(owner=request.user)
                .annotate(
                    document_count=Count("documents", distinct=True),
                    quiz_count=Count("quizzes", distinct=True),
                )
                .order_by("-updated_at")
            ),
            "summary": summary,
            "weak_topics": weak_topics,
            "mastery": mastery,
            "activity": activity,
            "scores": scores,
            "due_cards": due_cards,
            "recent_events": request.user.usage_events.select_related("course")[:12],
            "recent_material": GeneratedArtifact.objects.filter(
                user=request.user, course=course
            ).select_related("course").order_by("-created_at")[:4],
            "recent_sessions": (
                ChatSession.objects.filter(user=request.user, course=course)
                .select_related("course")
                .annotate(
                    question_count=Count(
                        "messages", filter=Q(messages__role="user"), distinct=True
                    )
                )
                .order_by("-updated_at")[:3]
            ),
            "active_course": course,
        },
    )


@login_required
def knowledge_map_view(request):
    """Visual knowledge graph of courses, topics and documents."""
    from apps.courses.models import Course
    from apps.quizzes.models.flashcard import Flashcard

    user = request.user
    courses = Course.objects.filter(owner=user, is_archived=False)
    nodes = []
    links = []
    node_ids = set()

    def add_node(nid, label, group, size=1):
        if nid in node_ids:
            return
        node_ids.add(nid)
        nodes.append({"id": nid, "label": label, "group": group, "size": size})

    for c in courses:
        cid = f"course:{c.id}"
        add_node(cid, c.code, "course", 18)
        # topics from flashcards
        topics = set(
            Flashcard.objects.filter(user=user, deck__course=c)
            .values_list("topic", flat=True)
            .distinct()
        )
        for t in topics:
            if not t:
                continue
            tid = f"topic:{c.id}:{t}"
            add_node(tid, t, "topic", 10)
            links.append({"source": cid, "target": tid})
        # documents
        for d in c.documents.all()[:20]:
            did = f"doc:{d.id}"
            add_node(did, d.title[:30], "document", 8)
            links.append({"source": cid, "target": did})

    set_breadcrumbs(request, ("Knowledge map", reverse("dashboard:knowledge-map")))
    return render(
        request,
        "dashboard/knowledge_map.html",
        {"nodes": nodes, "links": links},
    )


@admin_required
def admin_console_view(request):
    """The platform console.

    One page for whoever runs the platform: how many students there are
    and whether that number is growing, what the document pipeline is
    doing, what the platform was used for, and whether the pieces it runs
    on are healthy.  The Django admin is one link away for editing a
    record.
    """
    from . import admin_console

    set_breadcrumbs(request, ("Admin console", reverse("dashboard:admin-console")))

    counters = admin_console.platform_counters()
    pipeline = admin_console.document_pipeline()

    return render(
        request,
        "dashboard/admin_console.html",
        {
            "counters": counters,
            "pipeline": pipeline,
            "failed_documents": admin_console.failed_documents(),
            "stuck_documents": admin_console.stuck_documents(),
            "top_courses": admin_console.top_courses(),
            "top_students": admin_console.top_students(),
            "recent_students": admin_console.recent_students(),
            "usage": admin_console.usage_breakdown(),
            "refusals": admin_console.refusal_rate(),
            "health": admin_console.platform_health(),
            "window_days": admin_console.WINDOW_DAYS,
        },
    )
