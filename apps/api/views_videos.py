"""GET /api/learner/videos/ - YouTube videos for a topic or a concept, ranked against the notes.

``?course=<uuid>&q=<text>&concept=<id>&language=en|bn|auto&shown=1-8``. The course must be
the student's own; the concept, if given, must belong to it. Always 200 with
``{query, topic, language, source, videos, search_url}``: ``source`` is
``youtube`` or ``search_link`` (no key, over quota, offline - see
apps/learner/videos.py).
"""

from __future__ import annotations

from django.core.exceptions import ValidationError
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import UserRateThrottle
from rest_framework.views import APIView

from apps.courses.models import Course
from apps.learner.models import Concept
from apps.learner.videos import suggest_videos

#: Longest request text accepted (a tutor question is passed as it is).
MAX_QUERY = 300
#: Most videos one request may ask for (``shown``; the same single search, re-ranked).
MAX_SHOWN = 8


class VideoSuggestionThrottle(UserRateThrottle):
    """Per user and hour (``RATE_LIMIT_VIDEOS``); every new search costs YouTube quota."""

    scope = "video_suggestions"


def _error(code: str, message: str, http_status: int) -> Response:
    return Response({"error": {"code": code, "message": message}}, status=http_status)


class VideoSuggestionsView(APIView):
    permission_classes = [IsAuthenticated]
    throttle_classes = [VideoSuggestionThrottle]

    def get(self, request):
        params = request.query_params
        course_id = (params.get("course") or "").strip()
        if not course_id:
            return _error("missing_course", "Choose a course.", status.HTTP_400_BAD_REQUEST)
        from apps.courses.access import course_for

        course = course_for(request.user, course_id)  # own or joined (class mode)
        if course is None:
            return _error("not_found", "That course does not exist.", status.HTTP_404_NOT_FOUND)

        concept = None
        raw_concept = (params.get("concept") or "").strip()
        if raw_concept:
            try:
                concept = (Concept.objects.select_related("source_document")
                           .filter(pk=int(raw_concept), course=course).first())
            except (TypeError, ValueError):
                concept = None
            if concept is None:
                return _error("not_found", "That concept does not exist.", status.HTTP_404_NOT_FOUND)

        q = (params.get("q") or "").strip()
        if len(q) > MAX_QUERY:
            return _error("too_long", "That is too long - name the topic in a few words.",
                          status.HTTP_400_BAD_REQUEST)
        # Read with the tutor: the document and page open in the reader - the page names the topic.
        page_args, refused = _page_args(request.user, course, params)
        if refused is not None:
            return refused
        if not q and concept is None and not page_args:
            return _error("missing_topic", "Say what the videos should be about.", status.HTTP_400_BAD_REQUEST)
        language = (params.get("language") or "auto").strip().lower()
        if language not in ("en", "bn", "auto"):
            return _error("invalid_language", "language must be one of: en, bn, auto.",
                          status.HTTP_400_BAD_REQUEST)

        try:
            shown = min(MAX_SHOWN, max(1, int(params.get("shown") or 0))) if params.get("shown") else None
        except (TypeError, ValueError):
            return _error("invalid_shown", f"shown must be a number from 1 to {MAX_SHOWN}.", status.HTTP_400_BAD_REQUEST)
        return Response(suggest_videos(request.user, course, q=q, concept=concept, language=language, shown=shown,
                                       **page_args))


def _page_args(user, course, params) -> tuple[dict, Response | None]:
    """``({page_topics, page_title}, None)`` for a readable ``document`` + ``page`` of ``course``."""
    raw = (params.get("document") or "").strip()
    if not raw:
        return {}, None
    from apps.learner.videos import document_topic, page_topics

    from .chat_reading import _page_count, _readable_document

    document = _readable_document(user, raw)
    if document is None:
        return {}, _error("document_not_found", "That document does not exist.", status.HTTP_404_NOT_FOUND)
    if document.course_id != course.id:
        return {}, _error("document_mismatch", "That document is not in this course.", status.HTTP_400_BAD_REQUEST)
    try:
        page = int(params.get("page") or 1)
    except (TypeError, ValueError):
        page = 0
    count = _page_count(document)
    if not 1 <= page <= count:
        return {}, _error("invalid_page", f"This document has {count} pages.", status.HTTP_400_BAD_REQUEST)
    return {"page_topics": page_topics(document, page), "page_title": document_topic(document)}, None
