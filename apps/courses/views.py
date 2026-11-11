"""Course management views."""

from __future__ import annotations

import logging

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_http_methods

from apps.core.models import UsageEvent
from apps.core.navigation import set_breadcrumbs
from apps.documents.models import Document

from .forms import CourseForm
from .models import Course

logger = logging.getLogger("studymate.courses")


def _owned_course(request, pk) -> Course:
    """Fetch a course the signed-in user owns, or raise 404."""
    return get_object_or_404(Course, pk=pk, owner=request.user)


def _record_event(request, course, event_type: str, description: str) -> None:
    """Record a course activity event for the dashboard."""
    UsageEvent.objects.create(
        user=request.user,
        course=course,
        event_type=event_type,
        description=description,
    )


@login_required
def course_list_view(request):
    """List the user's courses."""
    set_breadcrumbs(request, ("Courses", reverse("courses:list")))

    courses = (
        Course.objects.filter(owner=request.user)
        .annotate(
            document_count=Count("documents", distinct=True),
            quiz_count=Count("quizzes", distinct=True),
            artifact_count=Count("generated_artifacts", distinct=True),
            note_count=Count("notes", distinct=True),
        )
        .order_by("-updated_at")
    )

    query = request.GET.get("q", "").strip()
    if query:
        courses = courses.filter(
            Q(code__icontains=query)
            | Q(title__icontains=query)
            | Q(instructor__icontains=query)
        )

    return render(
        request,
        "courses/course_list.html",
        {"courses": courses, "query": query},
    )


@login_required
@require_http_methods(["GET", "POST"])
def course_create_view(request):
    """Create a course."""
    if request.method == "POST":
        form = CourseForm(request.POST)
        if form.is_valid():
            course = form.save(commit=False)
            course.owner = request.user
            from django.db import IntegrityError

            try:
                course.save()
            except IntegrityError:
                form.add_error("code", "A course with this code already exists.")
            else:
                try:
                    _record_event(
                        request,
                        course,
                        UsageEvent.EventType.COURSE_CREATED,
                        f"Created course '{course.code}'",
                    )
                except Exception as exc:  # noqa: BLE001
                    logger.warning("Could not record course creation event: %s", exc)
                messages.success(request, f"Course '{course.code}' created.")
                return redirect("courses:detail", pk=course.id)
    else:
        form = CourseForm()

    return render(request, "courses/course_form.html", {"form": form, "mode": "create"})


@login_required
@require_http_methods(["GET", "POST"])
def course_edit_view(request, pk):
    """Edit a course."""
    course = _owned_course(request, pk)

    if request.method == "POST":
        form = CourseForm(request.POST, instance=course)
        if form.is_valid():
            form.save()
            messages.success(request, "Course updated.")
            return redirect("courses:detail", pk=course.id)
    else:
        form = CourseForm(instance=course)

    return render(
        request,
        "courses/course_form.html",
        {"form": form, "mode": "edit", "course": course},
    )


@login_required
@require_http_methods(["POST"])
def course_delete_view(request, pk):
    """Delete a course and everything in it."""
    course = _owned_course(request, pk)
    code = course.code

    # Remove the course's vectors before deleting the rows, so a failure
    # leaves the material in place rather than indexing orphaned text.  The
    # uploaded files are removed by the ``post_delete`` receiver on
    # ``Document``, which the cascade fires for each of them.
    from apps.documents.cleanup import purge_course_material

    try:
        purge_course_material(course)
    except Exception:  # noqa: BLE001 - the rows are still deleted
        logger.warning("Could not remove the vectors of course %s", course.id)

    # The course is about to be deleted, so the event cannot point at it.
    UsageEvent.objects.create(
        user=request.user,
        course=None,
        event_type=UsageEvent.EventType.COURSE_DELETED,
        description=f"Deleted course '{code}'",
    )

    course.delete()
    messages.success(request, f"Course '{code}' and all its material were deleted.")
    return redirect("courses:list")


@login_required
def course_detail_view(request, pk):
    """A course workspace: documents, chats, quizzes and study tools."""
    course = _owned_course(request, pk)

    # Opening a course makes it the one the student is working in, so the
    # switcher in the top bar and the material page follow them.
    from apps.core.navigation import set_active_course

    set_active_course(request, course)

    set_breadcrumbs(
        request,
        ("Courses", reverse("courses:list")),
        (course.code, reverse("courses:detail", args=[course.id])),
    )

    documents = course.documents.all()
    sessions = course.chat_sessions.all()[:10]
    quizzes = course.quizzes.all()[:10]
    decks = course.flashcard_decks.all()[:10]

    # The material that was generated from *this* course.  It belongs to
    # the course, so it is shown here rather than only in the flat
    # material list.
    artifacts = course.generated_artifacts.select_related("course")[:6]
    notes = course.notes.select_related("course")[:6]

    from apps.dashboard.analytics import dashboard_summary, weak_topics_for

    summary = dashboard_summary(request.user, course)
    weak = weak_topics_for(request.user, course, limit=5)

    return render(
        request,
        "courses/course_detail.html",
        {
            "course": course,
            "documents": documents,
            "sessions": sessions,
            "quizzes": quizzes,
            "decks": decks,
            "artifacts": artifacts,
            "notes": notes,
            "artifact_count": course.generated_artifacts.count(),
            "note_count": course.notes.count(),
            "summary": summary,
            "weak_topics": weak,
            "ready_documents": documents.filter(status=Document.Status.READY).count(),
        },
    )
