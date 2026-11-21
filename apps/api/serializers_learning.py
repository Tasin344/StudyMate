"""Serializers of the learning area: quiz submission, sharing, groups, offline review."""

from __future__ import annotations

from django.conf import settings
from rest_framework import serializers

from apps.courses.models import Course
from apps.quizzes.reviews import CLIENT_REVIEW_ID_PATTERN

from .serializers import FlashcardReviewSerializer


class AnswerField(serializers.Field):
    """One submitted answer: an option index, a boolean or typed text."""

    default_error_messages = {
        "invalid": "Each answer must be an option number, true/false or text.",
        "negative": "An option number cannot be negative.",
        "too_long": "An answer can be at most {max} characters.",
    }

    def to_internal_value(self, data):
        if isinstance(data, bool):
            return data
        if isinstance(data, int):
            if data < 0:
                self.fail("negative")
            return data
        if isinstance(data, float) and data.is_integer():
            return self.to_internal_value(int(data))
        if isinstance(data, str):
            limit = settings.QUIZ_SHORT_ANSWER_MAX_CHARS
            if len(data) > limit:
                self.fail("too_long", max=limit)
            return data
        if data is None:
            return None
        self.fail("invalid")

    def to_representation(self, value):
        return value


class QuizSubmitSerializer(serializers.Serializer):
    """Input for submitting a quiz attempt.

    ``answers`` maps each question id to the chosen option index (multiple
    choice and true/false; ``true``/``false`` are accepted too) or to the
    typed text of a short answer.  The request must be JSON.
    """

    answers = serializers.DictField(child=AnswerField(allow_null=True), allow_empty=True)
    time_taken_seconds = serializers.IntegerField(min_value=0, required=False, default=0)

    def validate_answers(self, value):
        if not value:
            raise serializers.ValidationError(
                "No answers were received. Submit the quiz as JSON with an "
                "'answers' object mapping each question id to your answer."
            )
        if len(value) > 200:
            raise serializers.ValidationError("Too many answers submitted.")
        return value


# -- offline flashcard review ------------------------------------------------
def _client_review_id(required: bool) -> serializers.RegexField:
    return serializers.RegexField(
        CLIENT_REVIEW_ID_PATTERN,
        max_length=64,
        required=required,
        allow_blank=not required,
        error_messages={"invalid": "Use 8-64 letters, digits, '-', '_', '.' or ':'."},
    )


class OfflineFlashcardReviewSerializer(FlashcardReviewSerializer):
    """One review; ``client_review_id`` makes a retried or replayed review idempotent."""

    client_review_id = _client_review_id(required=False)
    reviewed_at = serializers.DateTimeField(required=False)


class SyncedReviewSerializer(serializers.Serializer):
    """One review from the offline queue."""

    client_review_id = _client_review_id(required=True)
    card = serializers.UUIDField()
    quality = serializers.IntegerField(min_value=0, max_value=5)
    reviewed_at = serializers.DateTimeField(required=False)


class ReviewSyncSerializer(serializers.Serializer):
    """The offline queue; each item is validated on its own so one bad entry cannot block the rest."""

    reviews = serializers.ListField(child=serializers.DictField(), allow_empty=True)

    def validate_reviews(self, value):
        limit = settings.OFFLINE_REVIEW_SYNC_MAX
        if len(value) > limit:
            raise serializers.ValidationError(f"Send at most {limit} reviews at a time.")
        return value


# -- practice my mistakes ----------------------------------------------------
class PracticeMistakesSerializer(serializers.Serializer):
    course = serializers.UUIDField(required=False, allow_null=True)
    limit = serializers.IntegerField(min_value=1, required=False)

    def validate_limit(self, value):
        top = settings.PRACTICE_MISTAKES_MAX
        if value > top:
            raise serializers.ValidationError(f"Ask for at most {top} questions.")
        return value

    def validate_course(self, value):
        if value is None:
            return None
        from apps.courses.access import course_for

        course = course_for(self.context["request"].user, value)  # own or joined
        if course is None:
            raise serializers.ValidationError("That course does not exist.")
        return course
