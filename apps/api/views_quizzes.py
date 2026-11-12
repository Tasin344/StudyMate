"""Quiz, attempt and flashcard review endpoints."""

from __future__ import annotations

from datetime import datetime

from django.db.models import Count, Max, Q, Sum
from django.db.models.functions import Coalesce
from django.utils import timezone
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from apps.ai_engine.exceptions import AIEngineError
from apps.ai_engine.generation import GenerationService
from apps.core.models import UsageEvent
from apps.quizzes.grading import grade_answers
from apps.quizzes.models import Flashcard, FlashcardDeck, Question, QuestionResponse, Quiz, QuizAttempt
from apps.quizzes.throttles import QuizSubmitThrottle

from .permissions import IsOwnerOrAdmin
from .serializers import (
    FlashcardDeckSerializer,
    FlashcardReviewSerializer,
    FlashcardSerializer,
    QuizAttemptSerializer,
    QuizDetailSerializer,
    QuizSerializer,
    QuizTakeSerializer,
)
from .serializers_learning import QuizSubmitSerializer
from .throttling import GenerationRateThrottle


def _student_safe_action(action) -> bool:
    """Actions that must never expose the quiz answer key to students."""
    return action in {"retrieve", "take"}


class QuizViewSet(viewsets.ModelViewSet):
    """List quizzes, take them and review the results."""

    serializer_class = QuizSerializer
    permission_classes = [IsAuthenticated, IsOwnerOrAdmin]
    http_method_names = ["get", "post", "delete", "head", "options"]

    def get_queryset(self):
        queryset = (
            Quiz.objects.filter(user=self.request.user)
            .select_related("course")
            .annotate(
                # The annotation names are prefixed because ``question_count``
                # and ``total_points`` are properties on the model, and a
                # property shadows an annotation of the same name.
                questions_annotated=Count("questions", distinct=True),
                points_annotated=Coalesce(Sum("questions__points"), 0.0),
                best_percentage_annotated=Max(
                    "attempts__percentage",
                    filter=Q(attempts__user=self.request.user),
                ),
            )
            # An aggregate annotation drops the ordering of the model, so
            # it is set again: a paginated list without an order is not
            # stable from one page to the next.
            .order_by("-created_at")
        )

        course_id = self.request.query_params.get("course")
        if course_id:
            queryset = queryset.filter(course_id=course_id)

        return queryset

    def get_serializer_class(self):
        if _student_safe_action(self.action):
            return QuizTakeSerializer
        return QuizSerializer

    def retrieve(self, request, *args, **kwargs):
        quiz = self.get_object()
        self._stamp_quiz_clock(request, quiz)
        serializer = self.get_serializer(quiz)
        return Response(serializer.data)

    @staticmethod
    def _stamp_quiz_clock(request, quiz) -> None:
        started = request.session.get("quiz_started_at")
        if not isinstance(started, dict):
            started = {}
        if str(quiz.id) not in started:
            started[str(quiz.id)] = timezone.now().isoformat()
            request.session["quiz_started_at"] = started
            request.session.modified = True

    def perform_create(self, serializer):
        """Attach the requesting user to a new quiz.

        ``Quiz.user`` is a non-nullable foreign key, so it has to be filled
        in here; without it every POST would fail on the NOT NULL
        constraint.
        """
        serializer.save(user=self.request.user)

    @action(detail=True, methods=["post"], throttle_classes=[QuizSubmitThrottle])
    def submit(self, request, pk=None):
        """Submit an attempt and score it."""
        quiz = self.get_object()
        serializer = QuizSubmitSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        answers = serializer.validated_data["answers"]
        questions = list(quiz.questions.select_related("source_document"))

        if not questions:
            return Response(
                {
                    "error": {
                        "code": "empty_quiz",
                        "message": "This quiz has no questions.",
                    }
                },
                status=status.HTTP_409_CONFLICT,
            )

        reported_seconds = serializer.validated_data["time_taken_seconds"]
        elapsed = self._elapsed_seconds(request, quiz, reported_seconds)
        if elapsed is None:
            return Response(
                {
                    "error": {
                        "code": "time_limit_exceeded",
                        "message": (
                            f"The time limit for '{quiz.title}' is "
                            f"{quiz.time_limit_seconds} seconds and it has passed."
                        ),
                    }
                },
                status=status.HTTP_409_CONFLICT,
            )

        summary = grade_answers(request.user, quiz.course, questions, answers)

        correct_count = 0
        earned = 0.0
        total = 0.0
        incorrect_topics: list[str] = []
        results = []
        responses = []

        for question in questions:
            grade = summary.grades[question.id]
            total += question.points
            points_earned = round(question.points * grade.score, 2)
            earned += points_earned
            if grade.is_correct:
                correct_count += 1
            elif question.topic:
                incorrect_topics.append(question.topic)

            is_choice = question.is_choice
            results.append(
                {
                    "question_id": str(question.id),
                    "question": question.text,
                    "question_type": question.question_type,
                    "options": question.options,
                    "correct_index": question.correct_index if is_choice else None,
                    "correct_answer": question.correct_answer,
                    "answer_text": question.correct_answer,
                    "chosen_index": grade.answer if is_choice else None,
                    "your_answer": grade.your_answer,
                    "is_correct": grade.is_correct,
                    "score": grade.score,
                    "points": question.points,
                    "points_earned": points_earned,
                    "feedback": grade.feedback,
                    "graded_by": grade.graded_by,
                    "explanation": question.explanation,
                    "topic": question.topic,
                    "source_citation": question.source_citation,
                    "source_document": str(question.source_document_id) if question.source_document_id else None,
                    "source_page": question.source_page,
                }
            )
            responses.append(
                QuestionResponse(
                    question=question,
                    user=request.user,
                    course=quiz.course,
                    question_type=question.question_type,
                    answer=grade.answer,
                    score=grade.score,
                    is_correct=grade.is_correct,
                    feedback=grade.feedback[:2000],
                    graded_by=grade.graded_by,
                )
            )

        earned = round(earned, 2)
        percentage = round((earned / total * 100) if total else 0.0, 2)

        from django.db import transaction

        with transaction.atomic():
            attempt = QuizAttempt.objects.create(
                quiz=quiz,
                user=request.user,
                course=quiz.course,
                answers={
                    str(question.id): summary.grades[question.id].answer
                    for question in questions
                    if str(question.id) in answers
                },
                score=earned,
                total_points=total,
                correct_count=correct_count,
                question_count=len(questions),
                percentage=percentage,
                time_taken_seconds=elapsed,
                incorrect_topics=sorted(set(incorrect_topics)),
            )
            for response in responses:
                response.attempt = attempt
            QuestionResponse.objects.bulk_create(responses)

            UsageEvent.objects.create(
                user=request.user,
                course=quiz.course,
                event_type=UsageEvent.EventType.QUIZ_ATTEMPT,
                description=f"Scored {percentage:.0f}% on '{quiz.title}'",
                metadata={"attempt_id": str(attempt.id)},
            )

        # The attempt is scored, so the clock for this quiz has done its
        # job.  A retake gets a fresh one.
        self._clear_quiz_clock(request, quiz)

        return Response(
            {
                "attempt": QuizAttemptSerializer(attempt).data,
                "results": results,
                "incorrect_topics": sorted(set(incorrect_topics)),
                "grading": {
                    "short_answers": summary.short_answers,
                    "graded_by": summary.graded_by,
                    "note": summary.note,
                },
            },
            status=status.HTTP_201_CREATED,
        )

    @action(detail=True, methods=["get"])
    def attempts(self, request, pk=None):
        """The user's attempt history for this quiz."""
        quiz = self.get_object()
        attempts = QuizAttempt.objects.filter(quiz=quiz, user=request.user)
        return Response(QuizAttemptSerializer(attempts, many=True).data)

    # -- helpers --------------------------------------------------------
    @staticmethod
    def _clear_quiz_clock(request, quiz) -> None:
        """Forget the start time of a finished attempt."""
        started = request.session.get("quiz_started_at")
        if not started:
            return
        started.pop(str(quiz.id), None)
        request.session["quiz_started_at"] = started
        request.session.modified = True

    @staticmethod
    def _elapsed_seconds(request, quiz, reported: int) -> int | None:
        """How long the student took, and whether the time limit has passed.

        The time limit of a quiz is enforced here, on the server, and not
        only by the timer in the browser: a student can edit the value the
        browser sends, but they cannot change the server's clock.  When the
        quiz was opened from this browser the server knows when that was
        and uses its own measurement.  Otherwise the reported time is used,
        and a reported time beyond the limit is refused.

        Returns:
            The number of seconds the attempt took, or ``None`` when the
            time limit has been exceeded.
        """
        limit = quiz.time_limit_seconds or 0

        started = (request.session.get("quiz_started_at") or {}).get(str(quiz.id))
        if started:
            try:
                started_at = datetime.fromisoformat(started)
            except (TypeError, ValueError):
                started_at = None
            if started_at is not None:
                if timezone.is_naive(started_at):
                    started_at = timezone.make_aware(
                        started_at, timezone.get_current_timezone()
                    )
                elapsed = int((timezone.now() - started_at).total_seconds())
                # The stamp is written when the page is served, so the
                # student gets a little slack for the page load and for the
                # browser clock running slightly ahead of the server's.
                grace = max(10, limit // 4) if limit else 0
                if limit and elapsed > limit + grace:
                    return None
                return max(0, elapsed)

        if limit and reported > limit:
            return None
        return reported

    @action(
        detail=False,
        methods=["post"],
        url_path="practice-weak-topics",
        throttle_classes=[GenerationRateThrottle],
    )
    def practice_weak_topics(self, request):
        """Generate a new quiz targeting the user's weak topics."""
        from rest_framework import serializers

        class PracticeWeakTopicsSerializer(serializers.Serializer):
            course = serializers.UUIDField()
            count = serializers.IntegerField(min_value=1, max_value=20, default=8)

            def validate_course(self, value):
                request = self.context.get("request")
                from apps.courses.models import Course as CourseModel

                try:
                    course = CourseModel.objects.get(pk=value)
                except (CourseModel.DoesNotExist, ValueError, TypeError) as exc:
                    raise serializers.ValidationError("That course does not exist.") from exc
                if course.owner_id != request.user.id:
                    raise serializers.ValidationError("You do not own this course.")
                return course

        serializer = PracticeWeakTopicsSerializer(data=request.data, context={"request": request})
        serializer.is_valid(raise_exception=True)
        course = serializer.validated_data["course"]
        count = serializer.validated_data.get("count", 8)

        from apps.dashboard.analytics import weak_topics_for

        topics = weak_topics_for(request.user, course)
        if not topics:
            return Response(
                {
                    "error": {
                        "code": "no_weak_topics",
                        "message": (
                            "There are no weak topics yet. Take a quiz first so the "
                            "system can spot the areas you struggle with."
                        ),
                    }
                },
                status=status.HTTP_409_CONFLICT,
            )

        topic_names = [topic["topic"] for topic in topics[:6]]

        try:
            output = GenerationService().generate_weak_topic_quiz(
                user_id=str(request.user.id),
                course_id=str(course.id),
                weak_topics=topic_names,
                count=max(1, min(count, 20)),
            )
        except AIEngineError as exc:
            return Response(
                {"error": {"code": "generation_failed", "message": str(exc)}},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )

        if not output.questions:
            return Response(
                {
                    "error": {
                        "code": "no_questions",
                        "message": "The AI could not create questions for these topics.",
                    }
                },
                status=status.HTTP_422_UNPROCESSABLE_ENTITY,
            )

        from django.db import transaction

        with transaction.atomic():
            quiz = Quiz.objects.create(
                user=request.user,
                course=course,
                title=f"{course.code} weak-topic practice",
                description="Generated from the topics you answered incorrectly.",
                difficulty="medium",
                source=Quiz.Source.WEAK_TOPICS,
                topic_tags=topic_names,
            )

            Question.objects.bulk_create(
                [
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
                    for order, generated in enumerate(output.questions)
                ]
            )

            from apps.documents.models import Document

            quiz.source_documents.set(Document.objects.filter(course=course))

        return Response(QuizTakeSerializer(quiz).data, status=status.HTTP_201_CREATED)


class QuizAttemptViewSet(viewsets.ReadOnlyModelViewSet):
    """Browse the user's attempt history."""

    serializer_class = QuizAttemptSerializer
    permission_classes = [IsAuthenticated, IsOwnerOrAdmin]

    def get_queryset(self):
        queryset = QuizAttempt.objects.filter(
            user=self.request.user
        ).select_related("quiz", "course")

        course_id = self.request.query_params.get("course")
        if course_id:
            queryset = queryset.filter(course_id=course_id)

        return queryset


class FlashcardDeckViewSet(viewsets.ReadOnlyModelViewSet):
    """List flashcard decks and review the cards in them."""

    serializer_class = FlashcardDeckSerializer
    permission_classes = [IsAuthenticated, IsOwnerOrAdmin]
    pagination_class = None

    def get_queryset(self):
        now = timezone.now()
        # The annotation names avoid the model's own ``card_count`` and
        # ``due_count`` properties, which have no setter.
        queryset = FlashcardDeck.objects.filter(
            user=self.request.user
        ).select_related("course").annotate(
            total_cards=Count("cards", distinct=True),
            cards_due=Count(
                "cards",
                filter=Q(cards__next_review_at__lte=now),
                distinct=True,
            ),
        )
        course_id = self.request.query_params.get("course")
        if course_id:
            queryset = queryset.filter(course_id=course_id)
        return queryset

    @action(detail=True, methods=["get"])
    def cards(self, request, pk=None):
        """The cards in a deck, optionally only the ones that are due."""
        deck = self.get_object()
        queryset = deck.cards.all()

        if request.query_params.get("due") == "true":
            queryset = queryset.filter(next_review_at__lte=timezone.now())

        return Response(FlashcardSerializer(queryset, many=True).data)

    @action(detail=True, methods=["get"])
    def due(self, request, pk=None):
        """The cards in this deck that are currently due for review."""
        deck = self.get_object()
        queryset = deck.cards.filter(next_review_at__lte=timezone.now())
        return Response(FlashcardSerializer(queryset, many=True).data)

    @action(detail=True, methods=["post"])
    def review(self, request, pk=None):
        """Record one card review and update its schedule."""
        deck = self.get_object()
        serializer = FlashcardReviewSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        try:
            card = deck.cards.get(pk=serializer.validated_data["card"])
        except (Flashcard.DoesNotExist, ValueError, TypeError):
            return Response(
                {
                    "error": {
                        "code": "not_found",
                        "message": "That card does not exist in this deck.",
                    }
                },
                status=status.HTTP_404_NOT_FOUND,
            )

        rating = serializer.validated_data.get("rating")
        was_correct = serializer.validated_data.get("was_correct")
        quality = serializer.validated_data.get("quality", serializer.validated_data.get("q"))
        if quality is not None:
            card.schedule_sm2(quality)
        elif rating is not None:
            card.schedule(rating=rating)
        else:
            card.schedule(was_correct=was_correct)

        UsageEvent.objects.create(
            user=request.user,
            course=deck.course,
            event_type=UsageEvent.EventType.FLASHCARD_REVIEWED,
            description=f"Reviewed a flashcard in '{deck.title}'",
        )

        return Response(FlashcardSerializer(card).data)
