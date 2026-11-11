"""Course models.

A Course organises a student's study material and is the primary isolation
boundary: every document, chat, quiz and flashcard belongs to exactly one
course, and courses are owned by exactly one user.
"""

from __future__ import annotations

import uuid

from django.conf import settings
from django.db import models
from django.utils.text import slugify


class Course(models.Model):
    """A course owned by a student."""

    class Color(models.TextChoices):
        INDIGO = "indigo", "Indigo"
        TEAL = "teal", "Teal"
        AMBER = "amber", "Amber"
        ROSE = "rose", "Rose"
        SKY = "sky", "Sky"
        EMERALD = "emerald", "Emerald"

    id = models.UUIDField(primary_key=True, editable=False, default=uuid.uuid4)
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="courses",
    )
    code = models.CharField(
        max_length=32,
        help_text="Course code, e.g. CSE-401.",
    )
    title = models.CharField(max_length=200)
    description = models.TextField(blank=True)
    semester = models.CharField(max_length=32, blank=True)
    instructor = models.CharField(max_length=150, blank=True)
    color = models.CharField(max_length=20, choices=Color.choices, default=Color.INDIGO)
    is_archived = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-updated_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["owner", "code"],
                name="unique_course_code_per_owner",
            )
        ]
        indexes = [models.Index(fields=["owner"]), models.Index(fields=["owner", "-updated_at"])]

    def __str__(self) -> str:
        return f"{self.code} - {self.title}"

    def save(self, *args, **kwargs):
        if not self.code:
            self.code = slugify(self.title)[:32]
        super().save(*args, **kwargs)

    # -- convenience ----------------------------------------------------
    @property
    def display_name(self) -> str:
        return f"{self.code} · {self.title}" if self.code else self.title

    @property
    def document_count(self) -> int:
        """How many documents the course holds.

        The course list, dashboard and API views annotate this name with a
        ``Count`` so they do not issue a query per row.  Django writes an
        annotation onto the instance with ``setattr``, which lands on the
        setter below, so the annotated value wins and the query is only
        run for a course that was fetched without one.
        """
        value = self.__dict__.get("_document_count")
        if value is not None:
            return value
        return self.documents.count()

    @document_count.setter
    def document_count(self, value: int) -> None:
        self.__dict__["_document_count"] = value

    @property
    def quiz_count(self) -> int:
        """How many quizzes the course holds.  See :attr:`document_count`."""
        value = self.__dict__.get("_quiz_count")
        if value is not None:
            return value
        return self.quizzes.count()

    @quiz_count.setter
    def quiz_count(self, value: int) -> None:
        self.__dict__["_quiz_count"] = value
