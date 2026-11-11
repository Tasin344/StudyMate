"""Planner models: deadlines, assignments, pomodoro, notes, feature flags."""
from __future__ import annotations

import uuid

from django.conf import settings
from django.db import models
from django.utils import timezone


class Deadline(models.Model):
    class Kind(models.TextChoices):
        EXAM = "exam", "Exam"
        ASSIGNMENT = "assignment", "Assignment"
        QUIZ = "quiz", "Quiz"
        PROJECT = "project", "Project"
        OTHER = "other", "Other"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="deadlines")
    course = models.ForeignKey("courses.Course", on_delete=models.CASCADE, related_name="deadlines", null=True, blank=True)
    title = models.CharField(max_length=200)
    kind = models.CharField(max_length=20, choices=Kind.choices, default=Kind.OTHER)
    due_at = models.DateTimeField()
    notes = models.TextField(blank=True)
    completed = models.BooleanField(default=False)
    completed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["due_at"]
        indexes = [models.Index(fields=["user", "due_at"])]

    def __str__(self):
        return f"{self.title} ({self.due_at})"

    def mark_complete(self):
        self.completed = True
        self.completed_at = timezone.now()
        self.save(update_fields=["completed", "completed_at", "updated_at"])


class Assignment(models.Model):
    class Status(models.TextChoices):
        TODO = "todo", "To do"
        IN_PROGRESS = "in_progress", "In progress"
        SUBMITTED = "submitted", "Submitted"
        GRADED = "graded", "Graded"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="assignments")
    course = models.ForeignKey("courses.Course", on_delete=models.CASCADE, related_name="assignments")
    title = models.CharField(max_length=200)
    description = models.TextField(blank=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.TODO)
    due_at = models.DateTimeField(null=True, blank=True)
    grade = models.DecimalField(max_digits=6, decimal_places=2, null=True, blank=True)
    max_grade = models.DecimalField(max_digits=6, decimal_places=2, default=100)
    rubric = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["user", "course"])]

    def __str__(self):
        return self.title


class PomodoroSession(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="pomodoro_sessions")
    course = models.ForeignKey("courses.Course", on_delete=models.SET_NULL, null=True, blank=True, related_name="pomodoro_sessions")
    started_at = models.DateTimeField(auto_now_add=True)
    ended_at = models.DateTimeField(null=True, blank=True)
    duration_minutes = models.PositiveIntegerField(default=25)
    completed = models.BooleanField(default=False)
    notes = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ["-started_at"]

    def finish(self, completed=True):
        self.ended_at = timezone.now()
        self.completed = completed
        self.save(update_fields=["ended_at", "completed"])


class StudyNote(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="study_notes")
    course = models.ForeignKey("courses.Course", on_delete=models.CASCADE, related_name="study_notes", null=True, blank=True)
    title = models.CharField(max_length=200, default="Untitled")
    body = models.TextField(blank=True)
    tags = models.JSONField(default=list, blank=True)
    pinned = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-updated_at"]

    def __str__(self):
        return self.title


class NoteVersion(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    note = models.ForeignKey(StudyNote, on_delete=models.CASCADE, related_name="versions")
    body = models.TextField()
    title = models.CharField(max_length=200)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]


class FeatureFlag(models.Model):
    key = models.CharField(max_length=80, unique=True)
    enabled = models.BooleanField(default=False)
    rollout_pct = models.PositiveIntegerField(default=0)
    description = models.TextField(blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    def is_on_for(self, user=None):
        if self.enabled or self.rollout_pct >= 100:
            return True
        if self.rollout_pct <= 0:
            return False
        if user is None:
            return False
        import hashlib

        bucket = int(hashlib.sha256(f"{self.key}:{user.id}".encode()).hexdigest(), 16) % 100
        return bucket < self.rollout_pct

    def __str__(self):
        return self.key