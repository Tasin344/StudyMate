"""Generated artifact models.

Summaries, glossaries, viva question sets and written-answer evaluations are
all "generated artifacts": they belong to a course, carry structured JSON
payloads, and reference the source material they were built from.
"""

from __future__ import annotations

import uuid

from django.conf import settings
from django.db import models


class GeneratedArtifact(models.Model):
    """A structured piece of AI-generated study material."""

    class Kind(models.TextChoices):
        SUMMARY = "summary", "Summary"
        GLOSSARY = "glossary", "Glossary"
        VIVA = "viva", "Viva questions"
        ANSWER_FEEDBACK = "answer_feedback", "Written answer feedback"
        QUIZ = "quiz", "Quiz"

    class Detail(models.TextChoices):
        SIMPLE = "simple", "Simple"
        DETAILED = "detailed", "Detailed"
        EXAM = "exam", "Exam-oriented"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="generated_artifacts",
    )
    course = models.ForeignKey(
        "courses.Course",
        on_delete=models.CASCADE,
        related_name="generated_artifacts",
    )
    kind = models.CharField(max_length=30, choices=Kind.choices, db_index=True)
    detail_level = models.CharField(
        max_length=20,
        choices=Detail.choices,
        default=Detail.SIMPLE,
    )
    title = models.CharField(max_length=255)
    #: Structured payload; shape depends on ``kind``.
    payload = models.JSONField(default=dict)
    #: Free-form text rendering used for exports and inline display.
    text = models.TextField(blank=True)
    source_documents = models.ManyToManyField(
        "documents.Document",
        blank=True,
        related_name="artifacts",
    )
    language = models.CharField(max_length=10, default="en")
    model_used = models.CharField(max_length=80, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["user", "course", "kind", "-created_at"])]

    def __str__(self) -> str:
        return f"{self.get_kind_display()}: {self.title}"


class Note(models.Model):
    """A bookmarked answer, summary or passage."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="notes",
    )
    course = models.ForeignKey(
        "courses.Course",
        on_delete=models.CASCADE,
        related_name="notes",
    )
    title = models.CharField(max_length=255)
    body = models.TextField(blank=True)
    kind = models.CharField(max_length=30, default="bookmark")
    source_message = models.ForeignKey(
        "chat.Message",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="notes",
    )
    source_artifact = models.ForeignKey(
        "ai_engine.GeneratedArtifact",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="notes",
    )
    tags = models.JSONField(default=list, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["user", "course"]), models.Index(fields=["user", "course", "-created_at"])]

    def __str__(self) -> str:
        return self.title
