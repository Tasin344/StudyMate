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
        MISTAKES = "mistakes", "Practice my mistakes"
        SHARED = "shared", "Imported from a share"
        MANUAL = "manual", "Manually created"
        DIAGNOSTIC = "diagnostic", "Starting check of a new course"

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
    #: Ids of the vector-store passages the quiz was written from: the next
    #: quiz of this student on the course prefers passages not listed on
    #: their recent quizzes (apps.ai_engine.quiz_freshness).
    source_chunks = models.JSONField(default=list, blank=True)
    #: The settings it was generated with (count, difficulty, document_ids,
    #: topic_hint, kind), so "New questions" can make another one like it.
    generation_settings = models.JSONField(default=dict, blank=True)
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
    """One question in a quiz: multiple choice, true/false or short answer.

    ``options``/``correct_index`` hold the answer key of choice questions (a
    true/false question has the options ``["True", "False"]``).  A short
    answer question has no options; it is graded against ``answer_text``
    (the model answer) and ``rubric`` (the key points that earn credit).
    """

    class QuestionType(models.TextChoices):
        MCQ = "mcq", "Multiple choice"
        TRUE_FALSE = "true_false", "True / false"
        SHORT_ANSWER = "short_answer", "Short answer"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    quiz = models.ForeignKey(Quiz, on_delete=models.CASCADE, related_name="questions")
    question_type = models.CharField(
        max_length=20,
        choices=QuestionType.choices,
        default=QuestionType.MCQ,
    )
    text = models.TextField()
    options = models.JSONField(default=list, blank=True, help_text="List of option strings.")
    correct_index = models.PositiveSmallIntegerField(default=0)
    answer_text = models.TextField(
        blank=True, help_text="Model answer of a short-answer question."
    )
    rubric = models.TextField(
        blank=True, help_text="Key points that earn credit, one per line."
    )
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
    def is_choice(self) -> bool:
        return self.question_type != self.QuestionType.SHORT_ANSWER

    @property
    def correct_answer(self) -> str:
        if not self.is_choice:
            return self.answer_text
        if 0 <= self.correct_index < len(self.options or []):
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


class QuestionResponse(models.Model):
    """How a student answered one question in one attempt.

    One row per question per attempt.  It keeps the graded score (0..1, so a
    short answer can earn partial credit) and the feedback, and it is what
    "practice my mistakes" selects from.
    """

    class GradedBy(models.TextChoices):
        EXACT = "exact", "Answer key"
        AI = "ai", "AI grader"
        LOCAL = "local", "Key-phrase match"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    attempt = models.ForeignKey(QuizAttempt, on_delete=models.CASCADE, related_name="responses")
    question = models.ForeignKey(Question, on_delete=models.CASCADE, related_name="responses")
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="question_responses",
    )
    course = models.ForeignKey(
        "courses.Course",
        on_delete=models.CASCADE,
        related_name="question_responses",
    )
    question_type = models.CharField(
        max_length=20,
        choices=Question.QuestionType.choices,
        default=Question.QuestionType.MCQ,
    )
    answer = models.JSONField(null=True, blank=True, help_text="Chosen index or typed answer.")
    score = models.FloatField(default=0.0, help_text="0..1; partial credit for short answers.")
    is_correct = models.BooleanField(default=False)
    feedback = models.TextField(blank=True)
    graded_by = models.CharField(max_length=10, choices=GradedBy.choices, default=GradedBy.EXACT)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["user", "-created_at"]),
            models.Index(fields=["user", "course", "-created_at"]),
        ]

    def __str__(self) -> str:
        return f"{self.user} - {self.question} ({self.score:.2f})"
