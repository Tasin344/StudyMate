"""Course endpoints."""

from __future__ import annotations

import logging

from django.db import IntegrityError, transaction
from django.db.models import Count, Q
from rest_framework import permissions, status, viewsets
from rest_framework.decorators import action
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import UserRateThrottle
from rest_framework.views import APIView

from apps.courses import access
from apps.courses.models import Course, CourseMembership
from apps.core.models import UsageEvent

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

#: Actions a class member may use on a shared course; everything else is the owner's.
MEMBER_ACTIONS = {"list", "retrieve", "statistics", "leave"}


class CourseAccess(permissions.BasePermission):
    """Members read (MEMBER_ACTIONS); only the owner changes. Second layer behind get_queryset."""

    def has_permission(self, request, view):
        return bool(request.user and request.user.is_authenticated)

    def has_object_permission(self, request, view, obj):
        if getattr(view, "action", None) in MEMBER_ACTIONS:
            return access.role(request.user, obj) is not None
        return access.is_owner(request.user, obj)


class ClassJoinThrottle(UserRateThrottle):
    scope = "class_join"


class CourseViewSet(viewsets.ModelViewSet):
    """CRUD for the signed-in user's courses, plus the shared courses they joined (class mode).

    The queryset is already scoped to the requesting user - joined courses only
    for the read actions - so an id belonging to somebody else simply returns
    404 rather than exposing its existence.
    """

    serializer_class = CourseSerializer
    permission_classes = [IsAuthenticated, CourseAccess]
    pagination_class = None

    def get_queryset(self):
        user = self.request.user
        base = access.readable(user) if self.action in MEMBER_ACTIONS else Course.objects.filter(owner=user)
        queryset = base.select_related("owner").annotate(
            document_count=Count("documents", distinct=True),
            # Only the requester's quizzes: a shared course also holds its members' quizzes.
            quiz_count=Count("quizzes", distinct=True, filter=Q(quizzes__user=user)),
            member_total=Count("memberships", distinct=True),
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
                # The requester's own activity: a shared course also holds its members' chats and quizzes.
                "questions_asked": Message.objects.filter(
                    session__course=course, session__user=request.user, role="user"
                ).count(),
                "quizzes": Quiz.objects.filter(course=course, user=request.user).count(),
                "attempts": len(scored),
                "average_score": round(sum(scored) / len(scored), 1) if scored else 0.0,
                "best_score": max(scored) if scored else 0.0,
            }
        )

    # -- class mode (apps/courses/access.py) ------------------------------------
    @action(detail=True, methods=["post", "delete"])
    def sharing(self, request, pk=None):
        """Owner: POST turns sharing on or makes a new code; DELETE stops sharing (removes every member)."""
        course = self.get_object()
        if request.method == "DELETE":
            removed = access.stop_sharing(course)
            return Response({"join_code": None, "removed": removed})
        try:
            code = access.share(course)
        except access.ClassError as exc:
            return _class_error(exc)
        return Response({"join_code": code, "member_count": course.memberships.count()})

    @action(detail=True, methods=["get"])
    def members(self, request, pk=None):
        """Owner: who joined (names only - never their progress)."""
        course = self.get_object()
        rows = CourseMembership.objects.filter(course=course).select_related("user").order_by("joined_at")
        return Response({"results": [
            {"id": str(m.user_id), "name": getattr(m.user, "full_name", "") or m.user.username,
             "joined_at": m.joined_at.isoformat()}
            for m in rows
        ]})

    @action(detail=True, methods=["delete"], url_path=r"members/(?P<user_id>[0-9a-fA-F-]{1,40})")
    def remove_member(self, request, pk=None, user_id=None):
        course = self.get_object()
        if not access.remove_member(course, user_id):
            return Response({"error": {"code": "not_found", "message": "That student is not in this class."}},
                            status=status.HTTP_404_NOT_FOUND)
        return Response(status=status.HTTP_204_NO_CONTENT)

    @action(detail=True, methods=["post"])
    def leave(self, request, pk=None):
        """Member: leave the class (your own quizzes and progress are kept if you rejoin)."""
        course = self.get_object()
        if access.is_owner(request.user, course):
            return Response({"error": {"code": "own_course", "message": "You own this course: delete it instead."}},
                            status=status.HTTP_400_BAD_REQUEST)
        access.leave(request.user, course)
        return Response(status=status.HTTP_204_NO_CONTENT)


def _class_error(exc) -> Response:
    return Response({"error": {"code": exc.code, "message": exc.message}}, status=exc.status)


class ClassJoinView(APIView):
    """``POST /api/classes/join/ {code}`` -> the course joined (rate-limited: codes must not be guessable)."""

    permission_classes = [IsAuthenticated]
    throttle_classes = [ClassJoinThrottle]

    def post(self, request):
        try:
            course = access.join(request.user, (request.data or {}).get("code"))
        except access.ClassError as exc:
            return _class_error(exc)
        course = access.readable(request.user).select_related("owner").annotate(
            document_count=Count("documents", distinct=True),
            quiz_count=Count("quizzes", distinct=True, filter=Q(quizzes__user=request.user)),
            member_total=Count("memberships", distinct=True),
        ).get(pk=course.pk)
        return Response(CourseSerializer(course, context={"request": request}).data, status=status.HTTP_201_CREATED)
