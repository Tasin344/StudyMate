"""Serializers of the learning area: quiz submission, sharing, groups, offline review."""

from __future__ import annotations

from django.conf import settings
from rest_framework import serializers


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
