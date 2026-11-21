"""Course endpoints."""

from __future__ import annotations

import logging

from django.db import IntegrityError, transaction
from django.db.models import Count, Q
from rest_framework import viewsets
from rest_framework.decorators import action
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from apps.courses.models import Course
from apps.core.models import UsageEvent

from .permissions import IsOwnerOrAdmin
from .serializers import CourseSerializer

logger = logging.getLogger("studymate.api")



#: Attempts at deleting a course whose related rows change meanwhile.
DELETE_ATTEMPTS = 3


def _delete_course(course) -> None:
    """Delete ``course`` and everything that belongs to it.

    Django collects the related rows first and deletes the course last: a row
    added in between - the course page's tutor opening its chat in another
    tab, a quiz being saved - makes MySQL refuse the delete (error 1451).
    Collect again and retry instead of failing the request.
    """
    for attempt in range(1, DELETE_ATTEMPTS + 1):
        try:
            with transaction.atomic():
                course.delete()
            return
        except IntegrityError:
            if attempt == DELETE_ATTEMPTS:
                raise
            logger.info("Course %s changed while it was deleted; trying again (%d)", course.pk, attempt)

class CourseViewSet(viewsets.ModelViewSet):
    """CRUD for the signed-in user's courses.

    The queryset is already scoped to the requesting user, so an id belonging
    to somebody else simply returns 404 rather than exposing its existence.
    """

    serializer_class = CourseSerializer
    permission_classes = [IsAuthenticated, IsOwnerOrAdmin]
    pagination_class = None

    def get_queryset(self):
        user = self.request.user
        queryset = Course.objects.filter(owner=user).annotate(
            document_count=Count("documents", distinct=True),
            quiz_count=Count("quizzes", distinct=True),
        )
        search = self.request.query_params.get("search")
        if search:
            queryset = queryset.filter(
                Q(code__icontains=search)
                | Q(title__icontains=search)
                | Q(instructor__icontains=search)
            )
        if self.request.query_params.get("archived") == "true":
            queryset = queryset.filter(is_archived=True)
        return queryset

    def perform_create(self, serializer):
        course = serializer.save(owner=self.request.user)
        # The saved instance carries no annotations, so the counts the
        # serializer declares would be missing from the response.  They are
        # set here so the create payload matches the list payload.
        course.document_count = 0
        course.quiz_count = 0
        try:
            UsageEvent.objects.create(
                user=self.request.user,
                course=course,
                event_type=UsageEvent.EventType.COURSE_CREATED,
                description=f"Created course '{course.code}'",
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("Could not record course creation event: %s", exc)

    def perform_update(self, serializer):
        serializer.save()

    def perform_destroy(self, instance):
        # The course is about to be deleted, so the event cannot point at it.
        UsageEvent.objects.create(
            user=self.request.user,
            course=None,
            event_type=UsageEvent.EventType.COURSE_DELETED,
            description=f"Deleted course '{instance.code}'",
        )

        # Remove the course's vectors before the rows go away, so a failure
        # leaves the material in place rather than indexing orphaned text.
        # The uploaded files are removed by the ``post_delete`` receiver on
        # ``Document``, which the cascade fires for each of them.
        from apps.documents.cleanup import purge_course_material

        try:
            purge_course_material(instance)
        except Exception:  # noqa: BLE001 - the rows are still deleted
            logger.warning("Could not remove the vectors of course %s", instance.id)

        _delete_course(instance)

    @action(detail=True, methods=["post"])
    def archive(self, request, pk=None):
        """Archive or unarchive a course."""
        course = self.get_object()
        course.is_archived = not course.is_archived
        course.save(update_fields=["is_archived", "updated_at"])
        return Response(self.get_serializer(course).data)

    @action(detail=True, methods=["get"])
    def statistics(self, request, pk=None):
        """Usage statistics for one course."""
        course = self.get_object()
        from apps.chat.models import Message
        from apps.documents.models import Document
        from apps.quizzes.models import Quiz, QuizAttempt

        attempts = QuizAttempt.objects.filter(course=course, user=request.user)
        scored = list(attempts.values_list("percentage", flat=True))

        return Response(
            {
                "course": course.title,
                "documents": Document.objects.filter(course=course).count(),
                "pages": sum(
                    Document.objects.filter(course=course).values_list(
                        "page_count", flat=True
                    )
                ),
                "chunks": sum(
                    Document.objects.filter(course=course).values_list(
                        "chunk_count", flat=True
                    )
                ),
                "questions_asked": Message.objects.filter(
                    session__course=course, role="user"
                ).count(),
                "quizzes": Quiz.objects.filter(course=course).count(),
                "attempts": len(scored),
                "average_score": round(sum(scored) / len(scored), 1) if scored else 0.0,
                "best_score": max(scored) if scored else 0.0,
            }
        )
