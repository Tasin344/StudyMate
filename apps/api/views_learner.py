"""Learner model API: the concept map, diagnosis, concept details, repair sessions, rebuilds.

    GET  /api/learner/map/?course=<id>         nodes (with mastery), edges, layout hints
    GET  /api/learner/diagnosis/?course=<id>   root causes and the next best step
    GET  /api/learner/focus/                   next best step across the user's courses
    GET  /api/learner/concepts/<id>/           definition, sources, items, history
    POST /api/learner/repair/   {concept}      a short quiz + flashcards + reader page
    POST /api/learner/rebuild/  {course}       rebuild the course's concept map (throttled)

Students only ever see their own courses.
"""

from __future__ import annotations

import uuid
from datetime import timedelta

from django.utils import timezone
from rest_framework import serializers, status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.api.serializers import FlashcardSerializer, QuizTakeSerializer
from apps.courses.access import course_for, readable
from apps.courses.models import Course
from apps.learner import services
from apps.learner.models import Concept, ConceptMap
from apps.learner.tasks import queue_concept_map
from apps.learner.throttles import LearnerRebuildThrottle, LearnerRepairThrottle

#: A map still "building" after this long is assumed interrupted and queued again.
BUILD_STALLED_AFTER = timedelta(minutes=10)


def _error(code: str, message: str, http_status: int) -> Response:
    return Response({"error": {"code": code, "message": message}}, status=http_status)


def _own_course(user, value, *, edit: bool = False):
    """An own course, or (read access) a shared course the user joined - class mode."""
    try:
        return course_for(user, uuid.UUID(str(value)), edit=edit)
    except (ValueError, TypeError):
        return None


class CourseQueryMixin:
    permission_classes = [IsAuthenticated]

    def course_or_error(self, request):
        value = request.query_params.get("course")
        if not value:
            return None, _error("course_required", "Choose a course.", status.HTTP_400_BAD_REQUEST)
        course = _own_course(request.user, value)
        if course is None:
            return None, _error("not_found", "That course does not exist.", status.HTTP_404_NOT_FOUND)
        return course, None


class ConceptMapView(CourseQueryMixin, APIView):
    def get(self, request):
        course, error = self.course_or_error(request)
        if error:
            return error
        state = ConceptMap.objects.filter(course=course).first()
        if state is not None and state.built_at is not None and state.status != ConceptMap.Status.BUILDING \
                and course.documents.filter(status="ready", processed_at__gt=state.built_at).exists():
            # A map older than its material (a document re-read after it was built - seen live: the
            # concepts kept names from a garbled Bangla text layer that had since been re-read).
            queue_concept_map(course.pk)
        elif (state is None or state.built_at is None) and course.documents.filter(status="ready").exists():
            # Material uploaded before the learner model existed: build its map now (or again,
            # when an earlier build was interrupted, e.g. by a server restart).
            stalled = state is not None and state.updated_at < timezone.now() - BUILD_STALLED_AFTER
            if state is None or state.status != ConceptMap.Status.BUILDING or stalled:
                queue_concept_map(course.pk)
        return Response(services.course_map(request.user, course))


class DiagnosisView(CourseQueryMixin, APIView):
    def get(self, request):
        course, error = self.course_or_error(request)
        if error:
            return error
        return Response(services.diagnose(request.user, course))


class FocusView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        return Response({"results": services.focus(request.user)})


class ConceptDetailView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, pk: int):
        concept = (Concept.objects.select_related("course", "source_document")
                   .filter(pk=pk, course__in=readable(request.user)).first())
        if concept is None:
            return _error("not_found", "That concept does not exist.", status.HTTP_404_NOT_FOUND)
        return Response(services.concept_detail(request.user, concept))


class RepairSerializer(serializers.Serializer):
    concept = serializers.IntegerField(min_value=1)


class RepairView(APIView):
    permission_classes = [IsAuthenticated]
    throttle_classes = [LearnerRepairThrottle]

    def post(self, request):
        serializer = RepairSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        concept = (Concept.objects.select_related("course", "source_document")
                   .filter(pk=serializer.validated_data["concept"], course__in=readable(request.user)).first())
        if concept is None:
            return _error("not_found", "That concept does not exist.", status.HTTP_404_NOT_FOUND)
        try:
            session = services.create_repair_session(request.user, concept)
        except services.RepairUnavailable:
            return _error("nothing_to_practise",
                          "There is nothing to practise for this concept yet. Generate a quiz or flashcards first.",
                          status.HTTP_409_CONFLICT)
        quiz = session["quiz"]
        return Response({
            "concept": {"id": concept.pk, "name": concept.name, "description": concept.description},
            "quiz": QuizTakeSerializer(quiz).data if quiz else None,
            "generated": session["generated"],
            "flashcards": FlashcardSerializer(session["flashcards"], many=True).data,
            "due_cards": session["due_cards"],
            "reader": session["reader"],
        }, status=status.HTTP_201_CREATED)


class RebuildSerializer(serializers.Serializer):
    course = serializers.UUIDField()
    refresh = serializers.BooleanField(default=False)


class RebuildView(APIView):
    permission_classes = [IsAuthenticated]
    throttle_classes = [LearnerRebuildThrottle]

    def post(self, request):
        serializer = RebuildSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        # Rebuilding the shared map is the owner's (class members read it).
        course = _own_course(request.user, serializer.validated_data["course"], edit=True)
        if course is None:
            return _error("not_found", "That course does not exist.", status.HTTP_404_NOT_FOUND)
        if not course.documents.filter(status="ready").exists():
            return _error("no_material", "Upload and process some material first.", status.HTTP_409_CONFLICT)
        queued = queue_concept_map(course.pk, refresh=serializer.validated_data["refresh"])
        state = ConceptMap.objects.filter(course=course).first()
        return Response({"queued": queued, "status": state.status if state else ConceptMap.Status.EMPTY},
                        status=status.HTTP_202_ACCEPTED)
