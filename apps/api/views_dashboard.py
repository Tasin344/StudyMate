"""Dashboard, analytics and semantic-search endpoints."""

from __future__ import annotations

import logging

from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from django.db.models import Q
from django.urls import reverse

from apps.ai_engine.models import GeneratedArtifact, Note
from apps.ai_engine.rag import RAGService
from apps.chat.models import ChatSession
from apps.courses.models import Course
from apps.documents.models import Document
from apps.quizzes.models import Quiz
from apps.dashboard.analytics import (
    activity_series,
    analytics_summary,
    dashboard_summary,
    quiz_score_series,
    topic_mastery_for,
    weak_topics_for,
)

from .exceptions import ai_error_message
from .permissions import IsOwnerOrAdmin
from .throttling import ChatRateThrottle

logger = logging.getLogger("studymate.api")


class DashboardViewSet(viewsets.ViewSet):
    """Progress tracking and weak-topic analytics."""

    permission_classes = [IsAuthenticated, IsOwnerOrAdmin]

    def _get_course(self, request) -> Course | None:
        course_id = request.query_params.get("course") or (
            request.data.get("course") if request.data else None
        )
        if not course_id:
            return None
        from apps.courses.access import course_for

        return course_for(request.user, course_id)  # own or joined (the analytics stay the user's own)

    @action(detail=False, methods=["get"])
    def summary(self, request):
        """Headline statistics for the dashboard."""
        course = self._get_course(request)
        return Response(dashboard_summary(request.user, course))

    @action(detail=False, methods=["get"], url_path="weak-topics")
    def weak_topics(self, request):
        """The topics the user answers incorrectly most often."""
        course = self._get_course(request)
        if course is None:
            # Without a course, aggregate across all of the user's courses.
            # The topics are merged by name rather than listed per course,
            # so one weak topic shows up once with the combined counts.
            return Response({"topics": weak_topics_for(request.user, limit=15)})

        return Response({"topics": weak_topics_for(request.user, course)})

    @action(detail=False, methods=["get"])
    def mastery(self, request):
        """Per-topic mastery, weakest first."""
        course = self._get_course(request)
        if course is None:
            # Same aggregation as the weak topics: all of the user's
            # courses, merged by topic name.
            return Response({"topics": topic_mastery_for(request.user)})
        return Response({"topics": topic_mastery_for(request.user, course)})

    @action(detail=False, methods=["get"])
    def activity(self, request):
        """Daily activity for the last 30 days."""
        try:
            days = max(1, min(90, int(request.query_params.get("days", 30))))
        except ValueError:
            days = 30
        return Response({"activity": activity_series(request.user, days)})

    @action(detail=False, methods=["get"])
    def scores(self, request):
        """Recent quiz scores."""
        course = self._get_course(request)
        return Response({"scores": quiz_score_series(request.user, course)})

    @action(detail=False, methods=["get"], url_path="analytics")
    def analytics(self, request):
        """Progress analytics: per-course mastery, study time, streak, docs."""
        course = self._get_course(request)
        return Response(analytics_summary(request.user, course))

    @action(detail=False, methods=["get"], url_path="knowledge-map")
    def knowledge_map(self, request):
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
            for d in c.documents.all()[:20]:
                did = f"doc:{d.id}"
                add_node(did, d.title[:30], "document", 8)
                links.append({"source": cid, "target": did})

        return Response({"nodes": nodes, "links": links})

    @action(detail=False, methods=["get"], url_path="recent-activity")
    def recent_activity(self, request):
        """The most recent usage events."""
        from apps.core.models import UsageEvent

        events = UsageEvent.objects.filter(user=request.user).select_related("course")
        course = self._get_course(request)
        if course is not None:
            events = events.filter(course=course)

        return Response(
            {
                "events": [
                    {
                        "id": str(event.id),
                        "event_type": event.event_type,
                        "description": event.description,
                        "course_code": event.course.code if event.course_id else "",
                        "created_at": event.created_at.isoformat(),
                    }
                    for event in events[:30]
                ]
            }
        )


class SearchViewSet(viewsets.ViewSet):
    """Semantic search across the signed-in user's material."""

    permission_classes = [IsAuthenticated, IsOwnerOrAdmin]
    throttle_classes = [ChatRateThrottle]

    @action(detail=False, methods=["get"])
    def material(self, request):
        """Find the pages and slides that cover a topic."""
        query = (request.query_params.get("q") or "").strip()
        course_id = request.query_params.get("course")

        if not query:
            return Response(
                {
                    "error": {
                        "code": "missing_query",
                        "message": "Enter something to search for.",
                    }
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        from apps.courses.access import course_for

        course = course_for(request.user, course_id)  # own or joined (class material is searchable)
        if course is None:
            return Response(
                {
                    "error": {
                        "code": "not_found",
                        "message": "That course does not exist.",
                    }
                },
                status=status.HTTP_404_NOT_FOUND,
            )

        try:
            result = RAGService().search(
                query,
                user_id=str(request.user.id),
                course_id=str(course.id),
                top_k=10,
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("Material search failed: %s", exc)
            return Response(
                {"error": {"code": "search_failed", "message": ai_error_message(exc)}},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )

        return Response(
            {
                "query": query,
                "results": [
                    {
                        "document_id": chunk.document_id,
                        "document_title": chunk.document_title,
                        "page_number": chunk.page_number,
                        "page_label": chunk.page_label,
                        "reference": chunk.citation,
                        "snippet": chunk.text[:600],
                        "similarity": round(chunk.similarity, 4),
                    }
                    for chunk in result.chunks
                ],
            }
        )

    @action(detail=False, methods=["get"])
    def workspace(self, request):
        """Search everything the student owns, for the command palette.

        The result is a list of *places* rather than passages: a course, a
        source document, a chat, a quiz, a note or a piece of generated
        material, each with a label and a URL to open it at.  Only the
        signed-in student's own objects are searched, and the search is a
        plain database filter, so it stays fast enough to run on every
        keystroke.
        """
        query = (request.query_params.get("q") or "").strip()
        if not query:
            return Response({"query": "", "results": []})

        user = request.user
        results: list[dict] = []
        seen: set[tuple] = set()

        def add(kind, icon, label, subtitle, url, score=0):
            # The same title can occur several times - a summary is
            # generated with a title that repeats - and the palette is
            # more useful with one entry per place than with ten copies
            # of the same line.
            key = (kind, label, url)
            if key in seen:
                return
            seen.add(key)
            results.append(
                {
                    "kind": kind,
                    "icon": icon,
                    "label": label,
                    "subtitle": subtitle,
                    "url": url,
                    "score": score,
                }
            )

        courses = (
            Course.objects.filter(owner=user)
            .filter(
                Q(code__icontains=query)
                | Q(title__icontains=query)
                | Q(instructor__icontains=query)
            )
            .order_by("-updated_at")[:5]
        )
        for course in courses:
            add(
                "course",
                "journal-bookmark",
                f"{course.code} · {course.title}",
                course.instructor or "Course",
                reverse("courses:detail", args=[course.id]),
                3,
            )

        documents = (
            Document.objects.filter(owner=user)
            .filter(
                Q(title__icontains=query) | Q(original_filename__icontains=query)
            )
            .select_related("course")[:6]
        )
        for document in documents:
            add(
                "document",
                "file-earmark-text",
                document.title,
                f"{document.course.code} · {document.get_status_display()}",
                reverse("documents:detail", args=[document.id]),
                2,
            )

        sessions = (
            ChatSession.objects.filter(user=user, title__icontains=query)
            .select_related("course")[:6]
        )
        for session in sessions:
            add(
                "chat",
                "chat-left-text",
                session.title,
                f"{session.course.code} · {session.message_count} messages",
                reverse("chat:detail", args=[session.id]),
                2,
            )

        quizzes = (
            Quiz.objects.filter(user=user, title__icontains=query)
            .select_related("course")[:6]
        )
        for quiz in quizzes:
            add(
                "quiz",
                "patch-question",
                quiz.title,
                f"{quiz.course.code} · {quiz.get_difficulty_display()}",
                reverse("quizzes:detail", args=[quiz.id]),
                2,
            )

        artifacts = (
            GeneratedArtifact.objects.filter(user=user, title__icontains=query)
            .select_related("course")[:6]
        )
        for artifact in artifacts:
            add(
                "artifact",
                "stars",
                artifact.title,
                f"{artifact.course.code} · {artifact.get_kind_display()} · {artifact.created_at:%d %b}",
                f"{reverse('exports:material')}?course={artifact.course_id}",
                1,
            )

        notes = (
            Note.objects.filter(user=user, title__icontains=query)
            .select_related("course")[:6]
        )
        for note in notes:
            add(
                "note",
                "bookmark",
                note.title,
                f"{note.course.code} · Saved note · {note.created_at:%d %b}",
                f"{reverse('exports:material')}?course={note.course_id}&kind=notes",
                1,
            )

        results.sort(key=lambda item: -item["score"])
        return Response({"query": query, "results": results[:24]})
