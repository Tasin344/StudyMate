"""Template context processors."""

from django.conf import settings
from django.middleware.csrf import get_token


def site_context(request):
    """Expose a few site-wide values to every template.

    ``get_token`` is called so that the CSRF cookie is always set, even on
    pages whose templates contain no form.  The JavaScript front-end reads
    that cookie to send the ``X-CSRFToken`` header with its API requests.

    The course the student is working in is exposed here as well, together
    with the list of courses the switcher in the top bar offers.  Both are
    needed on every page, and the courses query is a single indexed one.
    """
    context = {
        "SITE_NAME": "StudyMate AI",
        "MAX_UPLOAD_MB": settings.MAX_UPLOAD_MB,
        "RAG_TOP_K": settings.RAG_TOP_K,
        "RAG_SIMILARITY_THRESHOLD": settings.RAG_SIMILARITY_THRESHOLD,
    }

    try:
        context["CSRF_TOKEN"] = get_token(request)
    except Exception:  # pragma: no cover - non-HTTP request contexts
        context["CSRF_TOKEN"] = ""

    user = getattr(request, "user", None)
    if user is not None and user.is_authenticated:
        from .navigation import get_active_course, navigation_courses

        context["sm_courses"] = navigation_courses(user)
        context["sm_active_course"] = get_active_course(request)
    else:
        context["sm_courses"] = []
        context["sm_active_course"] = None

    # The breadcrumb trail, if the view set one.
    context["sm_breadcrumbs"] = getattr(request, "sm_breadcrumbs", [])

    return context
