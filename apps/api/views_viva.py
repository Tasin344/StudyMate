"""Viva simulator API: a rehearsed oral exam on the student's own material.

    POST /api/learner/viva/  {course, topic?: concept id, language: en|bn, length: 5-8}
         -> 201 the session: its plan (concepts only - a question stays hidden until it is asked)
            and the first question (``current``)
    GET  /api/learner/viva/?course=<id>     the student's sessions, newest first (summaries)
    GET  /api/learner/viva/<id>/            the session: transcript, rubric scores, scorecard when finished
    POST /api/learner/viva/<id>/answer/  {text, input_mode: text|voice}
         -> 200 {turn: the judged answer and the examiner's reaction, next: the next question or null,
                 session}
    POST /api/learner/viva/<id>/finish/     end now (unanswered questions are skipped) -> the session

Students only ever see their own sessions, courses and concepts (404
otherwise).  Starting a viva counts as one generation and every answer as one
tutor question (daily quotas: 429 ``quota_exceeded``); both are rate limited
per user (``viva_start`` / ``viva_answer`` scopes).
"""

from __future__ import annotations

import logging

from django.conf import settings
from django.core.exceptions import ValidationError
from rest_framework import serializers, status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.courses.models import Course
from apps.learner import viva
from apps.learner.models import Concept, TeachBackAttempt, VivaSession, VivaTurn
from apps.learner.throttles import VivaAnswerThrottle, VivaStartThrottle

from .views_ai import QuotaGuardMixin

logger = logging.getLogger("studymate.learner")


def _error(code: str, message: str, http_status: int) -> Response:
    return Response({"error": {"code": code, "message": message}}, status=http_status)


def _own_course(user, value) -> Course | None:
    """An own course, or a shared course the user joined (class mode): read access."""
    from apps.courses.access import course_for

    return course_for(user, value)


def _own_session(user, pk) -> VivaSession | None:
    return VivaSession.objects.select_related("course", "topic").filter(pk=pk, user=user).first()


def _concept_ref(concept: Concept | None) -> dict | None:
    return {"id": concept.pk, "name": concept.name} if concept is not None else None


def turn_payload(turn: VivaTurn) -> dict:
    return {
        "id": turn.pk,
        "number": turn.number,
        "position": turn.position,
        "kind": turn.kind,
        "concept": _concept_ref(turn.concept),
        "question": turn.question,
        "hint": turn.hint,
        "answer": turn.answer,
        "input_mode": turn.input_mode,
        "verdicts": turn.verdicts,
        "expected": turn.expected,
        "missed": turn.missed,
        "rubric": turn.rubric or None,
        "score": turn.score,
        "band": turn.band,
        "action": turn.action,
        "reaction": turn.reaction,
        "judge": turn.judge,
        "model": turn.model_name,
        "mastery": {"before": turn.mastery_before, "after": turn.mastery_after},
        "answered_at": turn.answered_at,
    }


def _summary(session: VivaSession) -> dict:
    return {
        "id": session.pk,
        "course": {"id": str(session.course_id), "code": session.course.code, "title": session.course.title},
        "topic": _concept_ref(session.topic),
        "language": session.language,
        "length": session.length,
        "status": session.status,
        "planner": session.planner,
        "model": session.model_name,
        "score": session.score,
        "grade": session.grade,
        "created_at": session.created_at,
        "finished_at": session.finished_at,
    }


def session_payload(session: VivaSession) -> dict:
    turns = list(session.turns.select_related("concept").order_by("position"))
    current = next((turn for turn in turns if turn.answered_at is None), None)
    asked = {turn.number for turn in turns}
    done = len({turn.number for turn in turns if turn.answered_at and turn.action in ("next", "finish")})
    if session.status == VivaSession.Status.FINISHED:
        done = len(session.plan)
    return {
        **_summary(session),
        "plan": [
            {"number": row["number"], "concept": row["concept"], "kind": row["kind"], "reason": row["reason"],
             **({"question": row["question"]} if row["number"] in asked else {})}
            for row in session.plan
        ],
        "turns": [turn_payload(turn) for turn in turns],
        "current": turn_payload(current) if current else None,
        "progress": {"number": current.number if current else min(done, session.length), "total": session.length,
                     "done": done},
        "scorecard": session.scorecard if session.status == VivaSession.Status.FINISHED else None,
    }


class VivaStartSerializer(serializers.Serializer):
    course = serializers.CharField()
    topic = serializers.IntegerField(min_value=1, required=False, allow_null=True)
    language = serializers.ChoiceField(choices=["en", "bn"], default="en")
    length = serializers.IntegerField(default=5)

    def validate_length(self, value: int) -> int:
        low, high = int(settings.VIVA_MIN_QUESTIONS), int(settings.VIVA_MAX_QUESTIONS)
        if not low <= value <= high:
            raise serializers.ValidationError(f"Choose {low} to {high} questions.", code="out_of_range")
        return value


class VivaAnswerSerializer(serializers.Serializer):
    text = serializers.CharField(trim_whitespace=True)
    input_mode = serializers.ChoiceField(choices=TeachBackAttempt.InputMode.choices,
                                         default=TeachBackAttempt.InputMode.TEXT)

    def validate_text(self, value: str) -> str:
        limit = int(settings.VIVA_MAX_ANSWER_CHARS)
        if len(value) > limit:
            raise serializers.ValidationError(f"Keep your answer under {limit} characters.", code="too_long")
        return value


class VivaListView(QuotaGuardMixin, APIView):
    permission_classes = [IsAuthenticated]

    def get_throttles(self):
        throttles = super().get_throttles()
        if self.request.method == "POST":
            throttles.append(VivaStartThrottle())
        return throttles

    def get(self, request):
        sessions = VivaSession.objects.filter(user=request.user).select_related("course", "topic")
        if request.query_params.get("course"):
            course = _own_course(request.user, request.query_params["course"])
            if course is None:
                return _error("not_found", "That course does not exist.", status.HTTP_404_NOT_FOUND)
            sessions = sessions.filter(course=course)
        limit = int(settings.VIVA_HISTORY_LIMIT)
        return Response({"results": [_summary(session) for session in sessions[:limit]]})

    def post(self, request):
        serializer = VivaStartSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        course = _own_course(request.user, data["course"])
        if course is None:
            return _error("not_found", "That course does not exist.", status.HTTP_404_NOT_FOUND)
        topic = None
        if data.get("topic"):
            topic = Concept.objects.filter(pk=data["topic"], course=course).first()
            if topic is None:
                return _error("not_found", "That concept does not exist.", status.HTTP_404_NOT_FOUND)
        try:
            session = viva.create_session(request.user, course, topic=topic, language=data["language"],
                                          length=data["length"])
        except viva.NoMaterial:
            return _error("no_material", "There is no processed material to ask about yet.",
                          status.HTTP_409_CONFLICT)
        logger.info("Viva started user=%s course=%s session=%s planner=%s", request.user.pk, course.pk, session.pk,
                    session.planner)
        return Response(session_payload(session), status=status.HTTP_201_CREATED)


class VivaDetailView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, pk: int):
        session = _own_session(request.user, pk)
        if session is None:
            return _error("not_found", "That viva does not exist.", status.HTTP_404_NOT_FOUND)
        return Response(session_payload(session))


class VivaAnswerView(QuotaGuardMixin, APIView):
    permission_classes = [IsAuthenticated]

    def get_throttles(self):
        return [*super().get_throttles(), VivaAnswerThrottle()]

    def post(self, request, pk: int):
        session = _own_session(request.user, pk)
        if session is None:
            return _error("not_found", "That viva does not exist.", status.HTTP_404_NOT_FOUND)
        serializer = VivaAnswerSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        try:
            turn, upcoming = viva.answer_turn(session, data["text"], input_mode=data["input_mode"])
        except viva.SessionFinished:
            return _error("finished", "This viva has ended.", status.HTTP_409_CONFLICT)
        session.refresh_from_db()
        logger.info("Viva answer user=%s session=%s turn=%s band=%s action=%s judge=%s in %dms", request.user.pk,
                    session.pk, turn.pk, turn.band, turn.action, turn.judge, turn.latency_ms)
        return Response({"turn": turn_payload(turn), "next": turn_payload(upcoming) if upcoming else None,
                         "session": session_payload(session)})


class VivaFinishView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, pk: int):
        session = _own_session(request.user, pk)
        if session is None:
            return _error("not_found", "That viva does not exist.", status.HTTP_404_NOT_FOUND)
        viva.finish_session(session)
        return Response(session_payload(session))
