"""The course the student is currently working in.

Almost everything in StudyMate belongs to a course: the documents, the
chats, the quizzes, the flashcards, the notes and the generated material.
The pages that cut across courses - the dashboard and the material list -
have to know which course the student is looking at, or they show a
mixture of two courses that cannot be reasoned about.

The choice is therefore remembered in the session and offered as a
switcher in the top bar.  Visiting a course page makes it the active
course, so the switcher follows the student around the application
instead of having to be set again on every page.
"""

from __future__ import annotations

from django.db.models import Count, Q

#: The session key the active course id is stored under.
SESSION_KEY = "sm_active_course"


def get_active_course(request):
    """The course the student is working in, or ``None``.

    The id is remembered in the session, but a course the student no
    longer owns is never returned: a stale id would show a course that
    does not exist, or worse, one that belongs to somebody else.
    """
    user = getattr(request, "user", None)
    if user is None or not user.is_authenticated:
        return None

    course_id = request.session.get(SESSION_KEY)
    if not course_id:
        return None

    from apps.courses.models import Course

    return (
        Course.objects.filter(pk=course_id, owner=user)
        .annotate(
            document_count=Count("documents", distinct=True),
            artifact_count=Count("generated_artifacts", distinct=True),
        )
        .first()
    )


def set_active_course(request, course) -> None:
    """Remember the course the student is working in."""
    if course is None:
        request.session.pop(SESSION_KEY, None)
    else:
        request.session[SESSION_KEY] = str(course.id)


def clear_active_course(request) -> None:
    """Forget the active course."""
    request.session.pop(SESSION_KEY, None)


def set_breadcrumbs(request, *crumbs) -> None:
    """Remember the breadcrumb trail of the page being rendered.

    Each crumb is a ``(label, url)`` pair.  The last one is the page the
    student is on, so the template renders it as text rather than as a
    link.  Storing the trail on the request keeps it out of the view's
    context dictionary, where it would be repeated on every page.
    """
    request.sm_breadcrumbs = [
        {"label": label, "url": url} for label, url in crumbs
    ]


def invalidate_navigation_courses(user) -> None:
    """Drop the cached navigation course list for a user."""
    from django.core.cache import cache

    uid = getattr(user, "pk", user)
    if uid is None:
        return
    cache.delete(f"studymate:navigation_courses:{uid}")


invalidate_navigation_cache = invalidate_navigation_courses
clear_navigation_courses = invalidate_navigation_courses


def navigation_courses(user):
    """The courses of a user, with the counts the switcher shows.

    The counts are annotations rather than properties so that the whole
    list costs a single query instead of one per course.
    """
    from apps.courses.models import Course

    return list(
        Course.objects.filter(owner=user)
        .annotate(
            document_count=Count("documents", distinct=True),
            # Per-user rows: a shared course (class mode) also holds its members' artifacts and notes.
            artifact_count=Count("generated_artifacts", distinct=True, filter=Q(generated_artifacts__user=user)),
            note_count=Count("notes", distinct=True, filter=Q(notes__user=user)),
            ready_document_count=Count(
                "documents",
                distinct=True,
                filter=Q(documents__status="ready"),
            ),
        )
        .order_by("-updated_at")
    )
