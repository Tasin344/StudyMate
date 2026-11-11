"""Chat session views."""

from __future__ import annotations

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_http_methods

from apps.core.navigation import set_breadcrumbs
from apps.courses.models import Course

from .models import ChatSession


@login_required
def session_list_view(request):
    """List the user's chat sessions."""
    set_breadcrumbs(request, ("Chats", reverse("chat:list")))

    sessions = (
        ChatSession.objects.filter(user=request.user)
        .select_related("course")
        .order_by("-updated_at")
    )

    course_id = request.GET.get("course")
    selected_course = None
    if course_id:
        selected_course = Course.objects.filter(pk=course_id, owner=request.user).first()
        if selected_course:
            sessions = sessions.filter(course=selected_course)

    return render(
        request,
        "chat/session_list.html",
        {
            "sessions": sessions,
            "courses": Course.objects.filter(owner=request.user, is_archived=False),
            "selected_course": selected_course,
        },
    )


@login_required
@require_http_methods(["GET", "POST"])
def session_create_view(request):
    """Start a new chat session in a course."""
    courses = Course.objects.filter(owner=request.user, is_archived=False)

    if not courses.exists():
        messages.warning(
            request, "Create a course and upload some material before starting a chat."
        )
        return redirect("courses:create")

    course_id = request.GET.get("course") or request.POST.get("course")
    selected = courses.filter(pk=course_id).first() if course_id else courses.first()

    if selected is None:
        messages.error(request, "That course does not exist.")
        return redirect("chat:list")

    if request.method == "POST":
        title = (request.POST.get("title") or "").strip() or "New chat"
        session = ChatSession.objects.create(
            user=request.user,
            course=selected,
            title=title,
            answer_style=request.POST.get("answer_style", "simple"),
            language=request.POST.get("language", "en"),
        )
        return redirect("chat:detail", pk=session.id)

    return render(
        request,
        "chat/session_form.html",
        {"courses": courses, "selected_course": selected},
    )


@login_required
def session_detail_view(request, pk):
    """A chat session: the conversation and the composer."""
    session = get_object_or_404(ChatSession, pk=pk, user=request.user)
    messages_list = session.messages.select_related("feedback").prefetch_related("citations")

    set_breadcrumbs(
        request,
        ("Chats", reverse("chat:list")),
        (session.title, reverse("chat:detail", args=[session.id])),
    )

    # The sidebar lists the conversations of *this* course, not of every
    # course: a student working in CSE401 should not be shown a CSE402
    # conversation in the middle of their own thread.
    course_sessions = (
        ChatSession.objects.filter(user=request.user, course=session.course)
        .order_by("-updated_at")[:40]
    )

    return render(
        request,
        "chat/session_detail.html",
        {
            "session": session,
            "chat_messages": messages_list,
            "course_sessions": course_sessions,
            "courses": Course.objects.filter(owner=request.user, is_archived=False),
        },
    )


@login_required
@require_http_methods(["POST"])
def session_delete_view(request, pk):
    """Delete a chat session."""
    session = get_object_or_404(ChatSession, pk=pk, user=request.user)
    session.delete()
    messages.success(request, "Chat deleted.")
    return redirect("chat:list")
