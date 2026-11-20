"""Watch plan API (apps/learner/watchplan.py) - the student's own courses only.

- ``GET  /api/learner/watch-plan/?course=<uuid>`` -> ``{plan | null, topics}`` (no YouTube search).
- ``POST /api/learner/watch-plan/`` ``{course, language}`` -> 201 ``{plan, topics}``: (re)builds the plan.
- ``POST /api/learner/watch-plan/items/<id>/<action>/`` with ``action`` one of
  ``watched``, ``swap`` (another video), ``moment`` (the minute that explains the
  concept, from the captions) and ``check`` (a three-question quiz, 201).
"""

from __future__ import annotations

from django.core.exceptions import ValidationError
from rest_framework import serializers, status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import UserRateThrottle
from rest_framework.views import APIView

from apps.api.serializers import QuizTakeSerializer
from apps.courses.models import Course
from apps.documents.youtube import TranscriptUnavailable
from apps.learner import services, watchplan
from apps.learner.models import Concept, WatchItem, WatchPlan


class WatchPlanThrottle(UserRateThrottle):
    """Plans built per user and hour (``RATE_LIMIT_WATCH_PLAN``): a build searches YouTube."""

    scope = "watch_plan"

    def allow_request(self, request, view):
        return request.method != "POST" or super().allow_request(request, view)


class WatchItemThrottle(UserRateThrottle):
    scope = "watch_item"


def _error(code: str, message: str, http_status: int) -> Response:
    return Response({"error": {"code": code, "message": message}}, status=http_status)


def _own_course(user, raw) -> Course | None:
    try:
        return Course.objects.filter(pk=str(raw or "").strip(), owner=user).first()
    except (ValueError, ValidationError):
        return None


class BuildSerializer(serializers.Serializer):
    course = serializers.UUIDField()
    language = serializers.ChoiceField(choices=["auto", "en", "bn"], default="auto")


class WatchPlanView(APIView):
    permission_classes = [IsAuthenticated]
    throttle_classes = [WatchPlanThrottle]

    def get(self, request):
        raw = (request.query_params.get("course") or "").strip()
        if not raw:
            return _error("missing_course", "Choose a course.", status.HTTP_400_BAD_REQUEST)
        course = _own_course(request.user, raw)
        if course is None:
            return _error("not_found", "That course does not exist.", status.HTTP_404_NOT_FOUND)
        plan = WatchPlan.objects.filter(user=request.user, course=course).first()
        return Response(self._body(request.user, course, plan))

    def post(self, request):
        serializer = BuildSerializer(data=request.data)
        if not serializer.is_valid():
            return _error("invalid", "Choose a course.", status.HTTP_400_BAD_REQUEST)
        course = _own_course(request.user, serializer.validated_data["course"])
        if course is None:
            return _error("not_found", "That course does not exist.", status.HTTP_404_NOT_FOUND)
        if not Concept.objects.filter(course=course).exists():
            return _error("no_topics",
                          "This course has no topics yet. Upload your notes or slides and build the knowledge map first.",
                          status.HTTP_409_CONFLICT)
        plan = watchplan.build_plan(request.user, course, language=serializer.validated_data["language"])
        return Response(self._body(request.user, course, plan), status=status.HTTP_201_CREATED)

    @staticmethod
    def _body(user, course, plan):
        return {
            "course": {"id": str(course.pk), "code": course.code, "title": course.title},
            "plan": watchplan.plan_payload(plan) if plan else None,
            "topics": watchplan.topics_payload(user, course, plan),
        }


ACTIONS = ("watched", "swap", "moment", "check")


class WatchItemView(APIView):
    permission_classes = [IsAuthenticated]
    throttle_classes = [WatchItemThrottle]

    def post(self, request, pk: int, action: str):
        if action not in ACTIONS:
            return _error("not_found", "Unknown action.", status.HTTP_404_NOT_FOUND)
        item = (WatchItem.objects.select_related("plan", "plan__course", "concept", "concept__course",
                                                 "concept__source_document")
                .filter(pk=pk, plan__user=request.user).first())
        if item is None:
            return _error("not_found", "That video is not in your watch plan.", status.HTTP_404_NOT_FOUND)
        if action == "watched":
            watchplan.mark_watched(item)
        elif action == "swap":
            watchplan.swap(item)
        elif action == "moment":
            try:
                watchplan.find_moment(item)
            except TranscriptUnavailable as exc:
                return _error(exc.code or "youtube_unreachable", str(exc), status.HTTP_503_SERVICE_UNAVAILABLE)
        else:
            try:
                session = watchplan.start_check(request.user, item)
            except services.RepairUnavailable:
                return _error("nothing_to_practise",
                              "There are no questions on this topic yet. Generate a quiz from your notes first.",
                              status.HTTP_409_CONFLICT)
            quiz = session.get("quiz")
            return Response({
                "item": watchplan.items_payload(item.plan, [item])[0],
                "quiz": QuizTakeSerializer(quiz).data if quiz else None,
                "reader": session.get("reader"),
            }, status=status.HTTP_201_CREATED)
        return Response({"item": watchplan.items_payload(item.plan, [item])[0]})
