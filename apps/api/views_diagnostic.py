"""The starting check of a new course (apps/learner/diagnostic.py) - the student's own courses only.

- ``GET  /api/learner/diagnostic/?course=<uuid>`` -> ``{state, quiz, questions, minutes, concepts}``.
- ``POST /api/learner/diagnostic/`` ``{course}`` -> 201 ``{quiz}`` (questions without the answer key).
"""

from __future__ import annotations

from django.core.exceptions import ValidationError
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.api.serializers import QuizTakeSerializer
from apps.courses.access import course_for
from apps.courses.models import Course
from apps.learner import diagnostic
from apps.learner.throttles import LearnerRepairThrottle


def _error(code: str, message: str, http_status: int) -> Response:
    return Response({"error": {"code": code, "message": message}}, status=http_status)


def _own_course(user, raw):
    """An own course, or a shared course the user joined (class mode): read access."""
    return course_for(user, raw)


class DiagnosticThrottle(LearnerRepairThrottle):
    """Only starting a check counts (it may write questions with the model)."""

    def allow_request(self, request, view):
        return request.method != "POST" or super().allow_request(request, view)


class DiagnosticView(APIView):
    permission_classes = [IsAuthenticated]
    throttle_classes = [DiagnosticThrottle]

    def get(self, request):
        raw = (request.query_params.get("course") or "").strip()
        if not raw:
            return _error("missing_course", "Choose a course.", status.HTTP_400_BAD_REQUEST)
        course = _own_course(request.user, raw)
        if course is None:
            return _error("not_found", "That course does not exist.", status.HTTP_404_NOT_FOUND)
        return Response(diagnostic.status(request.user, course))

    def post(self, request):
        course = _own_course(request.user, (request.data or {}).get("course"))
        if course is None:
            return _error("not_found", "That course does not exist.", status.HTTP_404_NOT_FOUND)
        if diagnostic.status(request.user, course)["state"] == "unavailable":
            return _error("no_topics", "This course has no topics yet. Upload your notes or slides first.",
                          status.HTTP_409_CONFLICT)
        try:
            quiz = diagnostic.create(request.user, course)
        except diagnostic.NothingToCheck:
            return _error("nothing_to_check",
                          "Questions could not be written right now. Please try again in a minute.",
                          status.HTTP_409_CONFLICT)
        return Response({"quiz": QuizTakeSerializer(quiz).data}, status=status.HTTP_201_CREATED)
