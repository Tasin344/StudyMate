"""Planner views: deadlines, assignments, pomodoro, notes."""
from __future__ import annotations

from datetime import datetime

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect, render
from django.core.exceptions import ValidationError
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.core.navigation import set_breadcrumbs
from apps.courses.models import Course

from .models import Assignment, Deadline, PomodoroSession, StudyNote, NoteVersion


@login_required
def planner_home(request):
    set_breadcrumbs(request, ("Planner", None))
    user = request.user
    now = timezone.now()
    deadlines = Deadline.objects.filter(user=user, completed=False).order_by("due_at")[:20]
    assignments = Assignment.objects.filter(user=user).order_by("-created_at")[:20]
    notes = StudyNote.objects.filter(user=user)[:12]
    courses = Course.objects.filter(owner=user).order_by("code")
    return render(request, "planner/home.html", {
        "deadlines": deadlines,
        "assignments": assignments,
        "notes": notes,
        "courses": courses,
        "now": now,
    })


@login_required
@require_POST
def deadline_create(request):
    title = request.POST.get("title", "").strip()
    if not title:
        return redirect("planner:home")
    course_id = request.POST.get("course") or None
    course = None
    if course_id:
        course = Course.objects.filter(id=course_id, owner=request.user).first()
    due_raw = request.POST.get("due_at")
    due_at = None
    if due_raw:
        try:
            due_at = datetime.fromisoformat(due_raw)
            if timezone.is_naive(due_at):
                due_at = timezone.make_aware(due_at)
        except ValueError:
            due_at = None
    if due_at is None:
        due_at = timezone.now()
    Deadline.objects.create(
        user=request.user,
        course=course,
        title=title,
        kind=request.POST.get("kind", "other"),
        due_at=due_at,
        notes=request.POST.get("notes", ""),
    )
    return redirect("planner:home")


@login_required
@require_POST
def deadline_toggle(request, pk):
    d = get_object_or_404(Deadline, pk=pk, user=request.user)
    if d.completed:
        d.completed = False
        d.completed_at = None
        d.save(update_fields=["completed", "completed_at", "updated_at"])
    else:
        d.mark_complete()
    return redirect("planner:home")


@login_required
@require_POST
def assignment_create(request):
    title = request.POST.get("title", "").strip()
    course_id = request.POST.get("course")
    course = None
    if course_id:
        try:
            course = Course.objects.filter(id=course_id, owner=request.user).first()
        except (ValueError, ValidationError):
            course = None
    if not title:
        return redirect("planner:home")
    if course is None:
        messages.error(request, "Choose a valid course.")
        return redirect("planner:home")
    due_raw = request.POST.get("due_at")
    due_at = None
    if due_raw:
        try:
            due_at = datetime.fromisoformat(due_raw)
            if timezone.is_naive(due_at):
                due_at = timezone.make_aware(due_at)
        except ValueError:
            due_at = None
    Assignment.objects.create(
        user=request.user,
        course=course,
        title=title,
        description=request.POST.get("description", ""),
        due_at=due_at,
    )
    return redirect("planner:home")


@login_required
@require_POST
def assignment_status(request, pk):
    a = get_object_or_404(Assignment, pk=pk, user=request.user)
    new_status = request.POST.get("status")
    if new_status in dict(Assignment.Status.choices):
        a.status = new_status
        if new_status == Assignment.Status.GRADED:
            grade = request.POST.get("grade")
            if grade:
                from decimal import Decimal, InvalidOperation

                try:
                    parsed = Decimal(grade)
                except (InvalidOperation, ValueError, TypeError):
                    messages.error(request, "Enter a valid grade.")
                    return redirect("planner:home")
                if parsed < 0 or parsed > a.max_grade:
                    messages.error(
                        request,
                        f"Grade must be between 0 and {a.max_grade}.",
                    )
                    return redirect("planner:home")
                a.grade = parsed
        a.save()
    return redirect("planner:home")


@login_required
@require_POST
def pomodoro_start(request):
    course_id = request.POST.get("course") or None
    course = None
    if course_id:
        course = Course.objects.filter(id=course_id, owner=request.user).first()
    raw_duration = request.POST.get("duration", 25)
    try:
        dur = int(raw_duration or 25)
    except (TypeError, ValueError):
        dur = 25
    dur = max(1, min(120, dur))
    PomodoroSession.objects.create(user=request.user, course=course, duration_minutes=dur)
    return redirect("planner:pomodoro")


@login_required
@require_POST
def pomodoro_finish(request, pk):
    s = get_object_or_404(PomodoroSession, pk=pk, user=request.user)
    completed = request.POST.get("completed", "1") == "1"
    s.finish(completed=completed)
    return redirect("planner:pomodoro")


@login_required
def pomodoro_view(request):
    set_breadcrumbs(request, ("Planner", None))
    sessions = PomodoroSession.objects.filter(user=request.user)[:20]
    courses = Course.objects.filter(owner=request.user).order_by("code")
    active = PomodoroSession.objects.filter(user=request.user, ended_at__isnull=True).first()
    return render(request, "planner/pomodoro.html", {
        "sessions": sessions,
        "courses": courses,
        "active": active,
    })


@login_required
def notes_list(request):
    set_breadcrumbs(request, ("Notes", None))
    notes = StudyNote.objects.filter(user=request.user)
    course_id = request.GET.get("course")
    if course_id:
        notes = notes.filter(course_id=course_id)
    courses = Course.objects.filter(owner=request.user).order_by("code")
    return render(request, "planner/notes.html", {
        "notes": notes,
        "courses": courses,
    })


@login_required
def note_create(request):
    if request.method == "POST":
        title = request.POST.get("title", "Untitled").strip() or "Untitled"
        body = request.POST.get("body", "")
        course_id = request.POST.get("course") or None
        course = None
        if course_id:
            course = Course.objects.filter(id=course_id, owner=request.user).first()
        note = StudyNote.objects.create(user=request.user, course=course, title=title, body=body)
        return redirect("planner:note-detail", pk=note.id)
    courses = Course.objects.filter(owner=request.user).order_by("code")
    return render(request, "planner/note_edit.html", {"courses": courses, "note": None})


@login_required
def note_detail(request, pk):
    note = get_object_or_404(StudyNote, pk=pk, user=request.user)
    return render(request, "planner/note_detail.html", {"note": note})


@login_required
def note_edit(request, pk):
    note = get_object_or_404(StudyNote, pk=pk, user=request.user)
    if request.method == "POST":
        NoteVersion.objects.create(note=note, title=note.title, body=note.body)
        # Retain only the most recent 50 versions.
        old_version_ids = list(
            NoteVersion.objects.filter(note=note)
            .order_by("-created_at")
            .values_list("id", flat=True)[50:]
        )
        if old_version_ids:
            NoteVersion.objects.filter(id__in=old_version_ids).delete()
        note.title = request.POST.get("title", note.title).strip() or note.title
        note.body = request.POST.get("body", note.body)
        course_id = request.POST.get("course")
        if course_id:
            note.course = Course.objects.filter(id=course_id, owner=request.user).first()
        else:
            note.course = None
        note.save()
        return redirect("planner:note-detail", pk=note.id)
    courses = Course.objects.filter(owner=request.user).order_by("code")
    return render(request, "planner/note_edit.html", {"note": note, "courses": courses})