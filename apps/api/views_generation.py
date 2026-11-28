"""Generation endpoints: summaries, quizzes, flashcards, viva, glossary, feedback."""

from __future__ import annotations

import json
import logging

from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from django.db import transaction

from apps.ai_engine.exceptions import AIEngineError
from apps.ai_engine.generation import GenerationService
from apps.ai_engine.models import GeneratedArtifact
from apps.core.models import UsageEvent
from apps.core.usage import GENERATION, current_collector, enforce_quota, record_ai_usage
from apps.documents.models import Document
from apps.quizzes.freshness import quiz_history
from apps.quizzes.models import Flashcard, FlashcardDeck, Question, Quiz

from .exceptions import ai_error_message
from .permissions import IsOwnerOrAdmin
from .serializers import (
    AnswerEvaluationRequestSerializer,
    FlashcardDeckSerializer,
    FlashcardRequestSerializer,
    GeneratedArtifactSerializer,
    QuizTakeSerializer,
    QuizRequestSerializer,
    SummaryRequestSerializer,
    VivaRequestSerializer,
)
from .throttling import AIRateLimitThrottle, GenerationRateThrottle
from .views_ai import QuotaGuardMixin


MAX_ARTIFACT_PAYLOAD_BYTES = 1_000_000

logger = logging.getLogger("studymate.api.generation")


def _cap_payload(payload):
    """Bound the size of a stored artifact payload."""
    try:
        serialized = json.dumps(payload, default=str)
    except (TypeError, ValueError):
        return {"truncated": True, "reason": "non_serialisable"}
    if len(serialized.encode("utf-8")) <= MAX_ARTIFACT_PAYLOAD_BYTES:
        return payload
    return {
        "truncated": True,
        "original_size": len(serialized.encode("utf-8")),
    }


class GenerationViewSet(QuotaGuardMixin, viewsets.ViewSet):
    """The automated study tools.

    All of these read the signed-in user's own course material and store the
    result so it can be reviewed and exported later.
    """

    permission_classes = [IsAuthenticated, IsOwnerOrAdmin]
    throttle_classes = [GenerationRateThrottle, AIRateLimitThrottle]

    def initial(self, request, *args, **kwargs):
        """Check the daily generation quota before any action runs the model.

        Runs after authentication, permissions and throttling, so an
        anonymous or throttled request is still answered with 401/403/429
        rate_limited first.
        """
        super().initial(request, *args, **kwargs)
        enforce_quota(request.user, GENERATION)

    def _service(self) -> GenerationService:
        return GenerationService()

    def _resolve_documents(self, course, document_ids) -> list[str]:
        """Keep only document ids that belong to this user's course."""
        if not document_ids:
            return []
        # The course's documents (its owner's; the course itself was checked: own or joined).
        allowed = set(
            str(pk)
            for pk in Document.objects.filter(course=course).values_list("id", flat=True)
        )
        return [str(doc_id) for doc_id in document_ids if str(doc_id) in allowed]

    @staticmethod
    def _no_questions(run, message: str):
        """422: nothing written, or (``no_new_questions``) nothing that was not a repeat."""
        if run is not None and run.exhausted:
            return Response(
                {
                    "error": {
                        "code": "no_new_questions",
                        "message": (
                            "You have already had every question this material gives right now. "
                            "Add more material, choose another topic, or retake a past quiz."
                        ),
                    }
                },
                status=status.HTTP_422_UNPROCESSABLE_ENTITY,
            )
        return Response(
            {"error": {"code": "no_questions", "message": message}},
            status=status.HTTP_422_UNPROCESSABLE_ENTITY,
        )

    def _fail(self, exc: AIEngineError):
        logger.warning("Generation failed: %s", exc)
        return Response(
            {"error": {"code": "generation_failed", "message": ai_error_message(exc)}},
            status=status.HTTP_503_SERVICE_UNAVAILABLE,
        )

    # -- summary --------------------------------------------------------
    @action(detail=False, methods=["post"])
    def summary(self, request):
        """Generate a section-by-section summary of the course material."""
        serializer = SummaryRequestSerializer(data=request.data, context={"request": request})
        serializer.is_valid(raise_exception=True)

        course = serializer.validated_data["course"]
        document_ids = self._resolve_documents(
            course, serializer.validated_data.get("document_ids")
        )

        try:
            output = self._service().generate_summary(
                user_id=str(request.user.id),
                course_id=str(course.id),
                detail=serializer.validated_data["detail"],
                document_ids=document_ids or None,
            )
        except AIEngineError as exc:
            return self._fail(exc)

        text = self._render_summary(output)
        with transaction.atomic():
            artifact = GeneratedArtifact.objects.create(
                user=request.user,
                course=course,
                kind=GeneratedArtifact.Kind.SUMMARY,
                detail_level=serializer.validated_data["detail"],
                title=f"Summary of {course.code}",
                payload=_cap_payload(output.model_dump()),
                text=text,
                language=serializer.validated_data["language"],
            )
            artifact.source_documents.set(
                Document.objects.filter(pk__in=document_ids) if document_ids
                else Document.objects.filter(course=course)
            )

            record_ai_usage(
                request.user,
                course=course,
                collector=current_collector(),
                event_type=UsageEvent.EventType.SUMMARY,
                description=f"Generated a summary of {course.code}",
            )

        return Response(GeneratedArtifactSerializer(artifact).data, status=status.HTTP_201_CREATED)

    # -- quiz -----------------------------------------------------------
    @action(detail=False, methods=["post"])
    def quiz(self, request):
        """Generate a quiz of new questions from the course material.

        Fresh every time (apps.ai_engine.quiz_freshness): written from the
        passages this student was quizzed on least, told what they were
        already asked, and free of repeats.  The response carries
        ``freshness`` = ``{requested, created, repeats_dropped, top_up}``.
        """
        serializer = QuizRequestSerializer(data=request.data, context={"request": request})
        serializer.is_valid(raise_exception=True)

        course = serializer.validated_data["course"]
        document_ids = self._resolve_documents(
            course, serializer.validated_data.get("document_ids")
        )
        count = serializer.validated_data["count"]
        difficulty = serializer.validated_data["difficulty"]
        topic_hint = serializer.validated_data.get("topic_hint", "")

        service = self._service()
        try:
            output = service.generate_quiz(
                user_id=str(request.user.id),
                course_id=str(course.id),
                count=count,
                difficulty=difficulty,
                document_ids=document_ids or None,
                topic_hint=topic_hint,
                mixed_types=True,
                history=quiz_history(request.user, course),
            )
        except AIEngineError as exc:
            return self._fail(exc)
        run = getattr(service, "last_quiz", None)

        if not output.questions:
            return self._no_questions(run, "The AI could not create questions from this material.")

        with transaction.atomic():
            quiz = Quiz.objects.create(
                user=request.user,
                course=course,
                title=f"{course.code} practice quiz",
                description=f"Generated from your {course.code} material.",
                difficulty=difficulty,
                source=Quiz.Source.GENERATED,
                topic_tags=sorted({q.topic for q in output.questions if q.topic}),
                source_chunks=list(run.chunk_ids) if run else [],
                generation_settings={
                    "kind": "generated",
                    "count": count,
                    "difficulty": difficulty,
                    "document_ids": document_ids,
                    "topic_hint": topic_hint,
                },
            )

            questions = []
            for order, generated in enumerate(output.questions):
                questions.append(
                    Question(
                        quiz=quiz,
                        question_type=generated.question_type,
                        text=generated.question,
                        options=generated.options,
                        correct_index=generated.correct_index,
                        answer_text=generated.answer_text,
                        rubric="\n".join(generated.rubric),
                        explanation=generated.explanation,
                        topic=generated.topic,
                        source_page=generated.source_page,
                        points=1.0,
                        order=order,
                    )
                )
            Question.objects.bulk_create(questions)

            try:
                record_ai_usage(
                    request.user,
                    course=course,
                    collector=current_collector(),
                    event_type=UsageEvent.EventType.QUIZ_GENERATED,
                    description=f"Generated a {len(questions)}-question quiz",
                    metadata={"freshness": run.as_dict()} if run else None,
                )
            except Exception as exc:  # noqa: BLE001
                logger.warning("Could not record quiz generation event: %s", exc)

            quiz.source_documents.set(
                Document.objects.filter(pk__in=document_ids) if document_ids
                else Document.objects.filter(course=course)
            )

        data = QuizTakeSerializer(quiz).data
        data["freshness"] = run.as_dict() if run else {
            "requested": count, "created": len(questions), "repeats_dropped": 0, "top_up": False,
        }
        return Response(data, status=status.HTTP_201_CREATED)

    # -- flashcards -----------------------------------------------------
    @action(detail=False, methods=["post"])
    def flashcards(self, request):
        """Generate a flashcard deck from the course material."""
        serializer = FlashcardRequestSerializer(data=request.data, context={"request": request})
        serializer.is_valid(raise_exception=True)

        course = serializer.validated_data["course"]
        document_ids = self._resolve_documents(
            course, serializer.validated_data.get("document_ids")
        )

        try:
            output = self._service().generate_flashcards(
                user_id=str(request.user.id),
                course_id=str(course.id),
                count=serializer.validated_data["count"],
                document_ids=document_ids or None,
            )
        except AIEngineError as exc:
            return self._fail(exc)

        if not output.cards:
            return Response(
                {
                    "error": {
                        "code": "no_cards",
                        "message": "The AI could not create flashcards from this material.",
                    }
                },
                status=status.HTTP_422_UNPROCESSABLE_ENTITY,
            )

        with transaction.atomic():
            deck = FlashcardDeck.objects.create(
                user=request.user,
                course=course,
                title=f"{course.code} flashcards",
                description=f"Generated from your {course.code} material.",
            )

            Flashcard.objects.bulk_create(
                [
                    Flashcard(
                        deck=deck,
                        user=request.user,
                        front=card.front,
                        back=card.back,
                        topic=card.topic,
                        source_page=card.source_page,
                    )
                    for card in output.cards
                ]
            )

            try:
                record_ai_usage(
                    request.user,
                    course=course,
                    collector=current_collector(),
                    event_type=UsageEvent.EventType.FLASHCARDS_GENERATED,
                    description=f"Generated {len(output.cards)} flashcards",
                )
            except Exception as exc:  # noqa: BLE001
                logger.warning("Could not record flashcards generation event: %s", exc)

            deck.source_documents.set(
                Document.objects.filter(pk__in=document_ids) if document_ids
                else Document.objects.filter(course=course)
            )

        return Response(FlashcardDeckSerializer(deck).data, status=status.HTTP_201_CREATED)

    # -- viva -----------------------------------------------------------
    @action(detail=False, methods=["post"])
    def viva(self, request):
        """Generate oral-exam style questions with model answers."""
        serializer = VivaRequestSerializer(data=request.data, context={"request": request})
        serializer.is_valid(raise_exception=True)

        course = serializer.validated_data["course"]
        document_ids = self._resolve_documents(
            course, serializer.validated_data.get("document_ids")
        )

        try:
            questions = self._service().generate_viva(
                user_id=str(request.user.id),
                course_id=str(course.id),
                count=serializer.validated_data["count"],
                document_ids=document_ids or None,
            )
        except AIEngineError as exc:
            return self._fail(exc)

        payload = {
            "questions": [q.model_dump() for q in questions],
        }
        text = self._render_viva(questions)

        with transaction.atomic():
            artifact = GeneratedArtifact.objects.create(
                user=request.user,
                course=course,
                kind=GeneratedArtifact.Kind.VIVA,
                title=f"{course.code} viva questions",
                payload=_cap_payload(payload),
                text=text,
                language=serializer.validated_data["language"],
            )
            artifact.source_documents.set(
                Document.objects.filter(pk__in=document_ids) if document_ids
                else Document.objects.filter(course=course)
            )

            record_ai_usage(
                request.user,
                course=course,
                collector=current_collector(),
                event_type=UsageEvent.EventType.VIVA_GENERATED,
                description=f"Generated {len(questions)} viva questions",
            )

        return Response(GeneratedArtifactSerializer(artifact).data, status=status.HTTP_201_CREATED)

    # -- glossary -------------------------------------------------------
    @action(detail=False, methods=["post"])
    def glossary(self, request):
        """Extract key terms and definitions from the course material."""
        serializer = SummaryRequestSerializer(data=request.data, context={"request": request})
        serializer.is_valid(raise_exception=True)

        course = serializer.validated_data["course"]
        document_ids = self._resolve_documents(
            course, serializer.validated_data.get("document_ids")
        )

        try:
            output = self._service().generate_glossary(
                user_id=str(request.user.id),
                course_id=str(course.id),
                document_ids=document_ids or None,
            )
        except AIEngineError as exc:
            return self._fail(exc)

        text = self._render_glossary(output)
        with transaction.atomic():
            artifact = GeneratedArtifact.objects.create(
                user=request.user,
                course=course,
                kind=GeneratedArtifact.Kind.GLOSSARY,
                title=f"{course.code} key terms",
                payload=_cap_payload(output.model_dump()),
                text=text,
                language=serializer.validated_data["language"],
            )
            artifact.source_documents.set(
                Document.objects.filter(pk__in=document_ids) if document_ids
                else Document.objects.filter(course=course)
            )

            record_ai_usage(
                request.user,
                course=course,
                collector=current_collector(),
                event_type=UsageEvent.EventType.GLOSSARY_GENERATED,
                description=f"Generated {len(output.terms)} glossary terms",
            )

        return Response(GeneratedArtifactSerializer(artifact).data, status=status.HTTP_201_CREATED)

    # -- written answer feedback ----------------------------------------
    @action(detail=False, methods=["post"], url_path="evaluate-answer")
    def evaluate_answer(self, request):
        """Evaluate a student's typed answer against the course material."""
        serializer = AnswerEvaluationRequestSerializer(
            data=request.data, context={"request": request}
        )
        serializer.is_valid(raise_exception=True)

        course = serializer.validated_data["course"]
        document_ids = self._resolve_documents(
            course, serializer.validated_data.get("document_ids")
        )

        try:
            evaluation = self._service().evaluate_written_answer(
                user_id=str(request.user.id),
                course_id=str(course.id),
                student_answer=serializer.validated_data["student_answer"],
                question=serializer.validated_data.get("question", ""),
                document_ids=document_ids or None,
            )
        except AIEngineError as exc:
            return self._fail(exc)

        with transaction.atomic():
            artifact = GeneratedArtifact.objects.create(
                user=request.user,
                course=course,
                kind=GeneratedArtifact.Kind.ANSWER_FEEDBACK,
                title=f"Feedback on '{serializer.validated_data.get('question', 'written answer')[:80]}'",
                payload=_cap_payload(evaluation.model_dump()),
                text=self._render_evaluation(evaluation),
                language=serializer.validated_data["language"],
            )

            artifact.source_documents.set(
                Document.objects.filter(pk__in=document_ids) if document_ids
                else Document.objects.filter(course=course)
            )

            record_ai_usage(
                request.user,
                course=course,
                collector=current_collector(),
                event_type=UsageEvent.EventType.ANSWER_FEEDBACK,
                description="Evaluated a written answer",
                metadata={"score": evaluation.score},
            )

        return Response(GeneratedArtifactSerializer(artifact).data, status=status.HTTP_201_CREATED)

    # -- rendering ------------------------------------------------------
    @staticmethod
    def _render_summary(output) -> str:
        lines = []
        if output.overview:
            lines.append(output.overview.strip())
            lines.append("")
        for section in output.sections:
            lines.append(section.heading)
            if section.summary:
                lines.append(section.summary)
            for point in section.key_points:
                lines.append(f"- {point}")
            lines.append("")
        return "\n".join(lines).strip()

    @staticmethod
    def _render_viva(questions) -> str:
        lines = []
        for index, question in enumerate(questions, start=1):
            lines.append(f"Q{index}. {question.question}")
            if question.model_answer:
                lines.append(f"Model answer: {question.model_answer}")
            for follow_up in question.follow_ups:
                lines.append(f"  Follow-up: {follow_up}")
            lines.append("")
        return "\n".join(lines).strip()

    @staticmethod
    def _render_glossary(output) -> str:
        lines = []
        for term in output.terms:
            lines.append(f"**{term.term}** — {term.definition}")
        return "\n".join(lines).strip()

    @staticmethod
    def _render_evaluation(evaluation) -> str:
        lines = [
            f"Score: {evaluation.score}/{evaluation.max_score}",
            f"Verdict: {evaluation.verdict}",
        ]
        if evaluation.strengths:
            lines.append("\nStrengths:")
            lines.extend(f"- {item}" for item in evaluation.strengths)
        if evaluation.gaps:
            lines.append("\nGaps:")
            lines.extend(f"- {item}" for item in evaluation.gaps)
        if evaluation.errors:
            lines.append("\nErrors:")
            lines.extend(f"- {item}" for item in evaluation.errors)
        if evaluation.model_answer:
            lines.append(f"\nModel answer:\n{evaluation.model_answer}")
        if evaluation.suggestions:
            lines.append("\nSuggestions:")
            lines.extend(f"- {item}" for item in evaluation.suggestions)
        return "\n".join(lines).strip()
