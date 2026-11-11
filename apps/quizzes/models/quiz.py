"""Quiz, Question and QuizAttempt models.

Quizzes are generated from a course's material.  Each question carries a
``topic`` tag, which is what the dashboard uses to identify a student's weak
areas and what "practice my weak topics" builds new quizzes from.
"""

from __future__ import annotations

import uuid

from django.conf import settings
from django.db import models


class Quiz(models.Model):
    """A generated multiple-choice quiz."""

    class Difficulty(models.TextChoices):
        EASY = "easy", "Easy"
        MEDIUM = "medium", "Medium"
        HARD = "hard", "Hard"

    class Source(models.TextChoices):
        GENERATED = "generated", "Generated from material"
        WEAK_TOPICS = "weak_topics", "Practice weak topics"
        MANUAL = "manual", "Manually created"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="quizzes",
    )
    course = models.ForeignKey(
        "courses.Course",
        on_delete=models.CASCADE,
        related_name="quizzes",
    )
    title = models.CharField(max_length=255)
    description = models.TextField(blank=True)
    difficulty = models.CharField(
        max_length=10,
        choices=Difficulty.choices,
        default=Difficulty.MEDIUM,
    )
    source = models.CharField(
        max_length=20,
        choices=Source.choices,
        default=Source.GENERATED,
    )
    time_limit_seconds = models.PositiveIntegerField(
        default=0,
        help_text="0 means untimed.",
    )
    topic_tags = models.JSONField(default=list, blank=True)
    is_published = models.BooleanField(default=True)
    source_documents = models.ManyToManyField(
        "documents.Document",
        blank=True,
        related_name="quizzes",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["course", "user"]), models.Index(fields=["user", "course", "-created_at"])]

    def __str__(self) -> str:
        return self.title

    def save(self, *args, **kwargs):
        if not self.title:
            self.title = "Quiz"
        super().save(*args, **kwargs)

    @property
    def question_count(self) -> int:
        return self.questions.count()

    @property
    def total_points(self) -> float:
        return sum(q.points for q in self.questions.all())


class Question(models.Model):
    """One multiple-choice question in a quiz."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    quiz = models.ForeignKey(Quiz, on_delete=models.CASCADE, related_name="questions")
    text = models.TextField()
    options = models.JSONField(default=list, help_text="List of option strings.")
    correct_index = models.PositiveSmallIntegerField(default=0)
    explanation = models.TextField(blank=True)
    topic = models.CharField(max_length=100, blank=True, db_index=True)
    source_document = models.ForeignKey(
        "documents.Document",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="questions",
    )
    source_page = models.PositiveIntegerField(null=True, blank=True)
    points = models.FloatField(default=1.0)
    order = models.PositiveSmallIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        # ``order`` alone is enough to sort the questions; including
        # ``created_at`` breaks ``bulk_create`` rows, which have no value
        # for an auto_now_add field.
        ordering = ["order"]
        indexes = [models.Index(fields=["quiz", "order"])]

    def __str__(self) -> str:
        return f"Q{self.order + 1}: {self.text[:60]}"

    @property
    def correct_answer(self) -> str:
        if 0 <= self.correct_index < len(self.options):
            return self.options[self.correct_index]
        return ""

    @property
    def source_citation(self) -> str:
        if self.source_document_id and self.source_page:
            label = "Slide" if self.source_document.file_type == "pptx" else "Page"
            return f"{self.source_document.title} · {label} {self.source_page}"
        return ""


class QuizAttempt(models.Model):
    """A student's attempt at a quiz."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    quiz = models.ForeignKey(Quiz, on_delete=models.CASCADE, related_name="attempts")
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="quiz_attempts",
    )
    course = models.ForeignKey(
        "courses.Course",
        on_delete=models.CASCADE,
        related_name="quiz_attempts",
    )
    answers = models.JSONField(default=dict, help_text="Map of question_id -> chosen index.")
    score = models.FloatField(default=0.0)
    total_points = models.FloatField(default=0.0)
    correct_count = models.PositiveIntegerField(default=0)
    question_count = models.PositiveIntegerField(default=0)
    percentage = models.FloatField(default=0.0)
    time_taken_seconds = models.PositiveIntegerField(default=0)
    incorrect_topics = models.JSONField(default=list, blank=True)
    completed_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-completed_at"]
        indexes = [models.Index(fields=["user", "course", "-completed_at"])]

    def __str__(self) -> str:
        return f"{self.user} - {self.quiz.title} ({self.percentage:.0f}%)"

    @property
    def passed(self) -> bool:
        return self.percentage >= 50.0
