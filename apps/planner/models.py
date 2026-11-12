"""Planner models: deadlines, assignments, tasks, study plans, calendar feed, notes."""
from __future__ import annotations

import secrets
import uuid

from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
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


class PersonalTask(models.Model):
    """A free-form to-do on the planner board (not tied to an assignment)."""

    class Status(models.TextChoices):
        TODO = "todo", "To do"
        IN_PROGRESS = "in_progress", "In progress"
        DONE = "done", "Done"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="personal_tasks")
    course = models.ForeignKey(
        "courses.Course", on_delete=models.SET_NULL, null=True, blank=True, related_name="personal_tasks"
    )
    title = models.CharField(max_length=200)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.TODO)
    position = models.PositiveIntegerField(default=0, help_text="Order within the status column.")
    due_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    #: Identifier the task had in the browser before it was imported
    #: (``studymate_todos`` in localStorage); makes the import idempotent.
    client_ref = models.CharField(max_length=64, null=True, blank=True, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["status", "position", "created_at"]
        indexes = [
            models.Index(fields=["user", "status", "position"]),
            models.Index(fields=["user", "due_at"]),
        ]
        constraints = [
            models.UniqueConstraint(fields=["user", "client_ref"], name="unique_personal_task_client_ref"),
        ]

    def __str__(self):
        return self.title

    def save(self, *args, **kwargs):
        # ``completed_at`` mirrors the status: stamped once on completion,
        # cleared when the task is reopened.
        if self.status == self.Status.DONE and self.completed_at is None:
            self.completed_at = timezone.now()
        elif self.status != self.Status.DONE:
            self.completed_at = None
        update_fields = kwargs.get("update_fields")
        if update_fields is not None and "status" in update_fields:
            kwargs["update_fields"] = {*update_fields, "completed_at", "updated_at"}
        super().save(*args, **kwargs)

    @classmethod
    def next_position(cls, user, status) -> int:
        last = cls.objects.filter(user=user, status=status).aggregate(m=models.Max("position"))["m"]
        return 0 if last is None else last + 1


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

def new_feed_token() -> str:
    return secrets.token_urlsafe(32)


class CalendarFeed(models.Model):
    """Secret URL under which a user's planner is published as iCalendar.

    The token is the only credential for the public ``.ics`` endpoint, so it
    is long, random and can be replaced at any time (``regenerate``), which
    makes every previously shared link stop working.
    """

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="calendar_feed")
    token = models.CharField(max_length=64, unique=True, default=new_feed_token, editable=False)
    created_at = models.DateTimeField(default=timezone.now, help_text="When the current token was issued.")
    last_accessed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "calendar feed"

    def __str__(self):
        return f"Calendar feed of {self.user}"

    def regenerate(self) -> None:
        self.token = new_feed_token()
        self.created_at = timezone.now()
        self.last_accessed_at = None
        self.save(update_fields=["token", "created_at", "last_accessed_at"])


class StudyPlan(models.Model):
    """An exam-prep schedule: daily study sessions from now until the exam."""

    MIN_DAILY_MINUTES = 15
    MAX_DAILY_MINUTES = 480

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="study_plans")
    course = models.ForeignKey(
        "courses.Course", on_delete=models.SET_NULL, null=True, blank=True, related_name="study_plans"
    )
    exam = models.ForeignKey(
        Deadline, on_delete=models.SET_NULL, null=True, blank=True, related_name="study_plans",
        help_text="The exam deadline this plan prepares for, if any.",
    )
    title = models.CharField(max_length=200)
    exam_date = models.DateField()
    start_date = models.DateField(default=timezone.localdate)
    daily_minutes = models.PositiveSmallIntegerField(
        default=60, validators=[MinValueValidator(MIN_DAILY_MINUTES), MaxValueValidator(MAX_DAILY_MINUTES)]
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["exam_date", "created_at"]
        indexes = [models.Index(fields=["user", "exam_date"])]

    def __str__(self):
        return f"{self.title} ({self.exam_date})"


class StudySession(models.Model):
    """One block of study on one day of a plan."""

    class Kind(models.TextChoices):
        READ = "read", "Read"
        QUIZ = "quiz", "Practice quiz"
        REVIEW = "review", "Flashcard review"
        PRACTICE = "practice", "Practice with the tutor"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    plan = models.ForeignKey(StudyPlan, on_delete=models.CASCADE, related_name="sessions")
    date = models.DateField()
    course = models.ForeignKey(
        "courses.Course", on_delete=models.SET_NULL, null=True, blank=True, related_name="study_sessions"
    )
    topic = models.CharField(max_length=200)
    kind = models.CharField(max_length=20, choices=Kind.choices)
    duration_minutes = models.PositiveSmallIntegerField()
    done = models.BooleanField(default=False)
    done_at = models.DateTimeField(null=True, blank=True)
    order = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["date", "order"]
        indexes = [models.Index(fields=["plan", "date"]), models.Index(fields=["date", "done"])]

    def __str__(self):
        return f"{self.get_kind_display()}: {self.topic} ({self.date})"
