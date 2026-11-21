"""Teach-back API: the student explains a concept, StudyMate checks the explanation.

    POST /api/learner/teachback/  {concept, text, language: auto|en|bn, input_mode: text|voice, peeked}
         -> 201 the checked attempt: a verdict per sentence, the key points (missed ones listed
            separately), score, tutor comment and the concept's mastery before -> after
    GET  /api/learner/teachback/?concept=<id>   the student's attempts on that concept, newest first
    GET  /api/learner/teachback/                the student's latest attempts on any concept

Students only ever see and check their own concepts (404 otherwise).  A check
counts as one tutor question (daily quota: 429 ``quota_exceeded``) and is rate
limited per user (``teachback`` scope, POST only).
"""

from __future__ import annotations

import logging

from django.conf import settings
from rest_framework import serializers, status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.ai_engine.verification import split_claims
from apps.learner import teachback
from apps.learner.models import Concept, TeachBackAttempt
from apps.learner.throttles import TeachBackThrottle

from .views_ai import QuotaGuardMixin

logger = logging.getLogger("studymate.learner")


def _error(code: str, message: str, http_status: int) -> Response:
    return Response({"error": {"code": code, "message": message}}, status=http_status)


def _own_concept(user, value) -> Concept | None:
    try:
        pk = int(value)
    except (TypeError, ValueError):
        return None
    from apps.courses.access import readable

    return (Concept.objects.select_related("course", "source_document")
            .filter(pk=pk, course__in=readable(user)).first())  # own or joined course


def concept_payload(concept: Concept) -> dict:
    return {
        "id": concept.pk,
        "name": concept.name,
        "course": {"id": str(concept.course_id), "code": concept.course.code, "title": concept.course.title},
    }


def attempt_payload(attempt: TeachBackAttempt) -> dict:
    return {
        "id": attempt.pk,
        "concept": concept_payload(attempt.concept),
        "text": attempt.text,
        "language": attempt.language,
        "input_mode": attempt.input_mode,
        "peeked": attempt.peeked,
        "verdicts": attempt.verdicts,
        "key_points": attempt.key_points,
        "missed": attempt.missed,
        "score": attempt.score,
        "correctness": attempt.correctness,
        "coverage": attempt.coverage,
        "comment": attempt.comment,
        "judge": attempt.judge,
        "model": attempt.model_name,
        "latency_ms": attempt.latency_ms,
        "mastery": {"before": attempt.mastery_before, "after": attempt.mastery_after},
        "created_at": attempt.created_at,
    }


class TeachBackRequestSerializer(serializers.Serializer):
    concept = serializers.IntegerField(min_value=1)
    text = serializers.CharField(trim_whitespace=True)
    language = serializers.ChoiceField(choices=["auto", "en", "bn"], default="auto")
    input_mode = serializers.ChoiceField(choices=TeachBackAttempt.InputMode.choices,
                                         default=TeachBackAttempt.InputMode.TEXT)
    peeked = serializers.BooleanField(default=False)

    def validate_text(self, value: str) -> str:
        max_chars = int(settings.TEACHBACK_MAX_CHARS)
        min_words = int(settings.TEACHBACK_MIN_WORDS)
        min_sentences = int(settings.TEACHBACK_MIN_SENTENCES)
        if len(value) > max_chars:
            raise serializers.ValidationError(f"Keep your explanation under {max_chars} characters.", code="too_long")
        if len(value.split()) < min_words:
            raise serializers.ValidationError(f"Write at least {min_words} words.", code="too_short")
        sentences = [claim for claim in split_claims(value) if len(claim.text.split()) >= 3]
        if len(sentences) < min_sentences:
            raise serializers.ValidationError(f"Write at least {min_sentences} full sentences.",
                                              code="too_few_sentences")
        return value


class TeachBackView(QuotaGuardMixin, APIView):
    permission_classes = [IsAuthenticated]

    def get_throttles(self):
        throttles = super().get_throttles()
        if self.request.method == "POST":
            throttles.append(TeachBackThrottle())
        return throttles

    def get(self, request):
        attempts = TeachBackAttempt.objects.filter(user=request.user).select_related("concept__course")
        concept = None
        if "concept" in request.query_params:
            concept = _own_concept(request.user, request.query_params.get("concept"))
            if concept is None:
                return _error("not_found", "That concept does not exist.", status.HTTP_404_NOT_FOUND)
            attempts = attempts.filter(concept=concept)
        limit = int(settings.TEACHBACK_HISTORY_LIMIT)
        return Response({
            "concept": concept_payload(concept) if concept else None,
            "results": [attempt_payload(attempt) for attempt in attempts[:limit]],
        })

    def post(self, request):
        serializer = TeachBackRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        concept = _own_concept(request.user, data["concept"])
        if concept is None:
            return _error("not_found", "That concept does not exist.", status.HTTP_404_NOT_FOUND)
        try:
            attempt = teachback.evaluate_explanation(
                request.user, concept, data["text"], language=data["language"], input_mode=data["input_mode"],
                peeked=data["peeked"],
            )
        except teachback.NoMaterial:
            return _error("no_material", "There is no processed material for this concept yet.",
                          status.HTTP_409_CONFLICT)
        logger.info("Teach-back check user=%s concept=%s score=%s judge=%s in %dms", request.user.pk,
                    concept.pk, attempt.score, attempt.judge, attempt.latency_ms)
        return Response(attempt_payload(attempt), status=status.HTTP_201_CREATED)
