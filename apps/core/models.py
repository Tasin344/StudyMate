"""Core app models.

`UsageEvent` is a lightweight activity log used by the dashboard (activity
timeline) and by the admin panel's usage statistics.
"""

from django.conf import settings
from django.db import models


class UsageEvent(models.Model):
    """A single recorded interaction with the platform."""

    class EventType(models.TextChoices):
        LOGIN = "login", "Login"
        COURSE_CREATED = "course_created", "Course created"
        COURSE_DELETED = "course_deleted", "Course deleted"
        DOCUMENT_UPLOAD = "document_upload", "Document uploaded"
        DOCUMENT_DELETED = "document_deleted", "Document deleted"
        DOCUMENT_PROCESSED = "document_processed", "Document processed"
        DOCUMENT_FAILED = "document_failed", "Document processing failed"
        CHAT_QUESTION = "chat_question", "Question asked"
        SUMMARY = "summary", "Summary generated"
        QUIZ_GENERATED = "quiz_generated", "Quiz generated"
        QUIZ_ATTEMPT = "quiz_attempt", "Quiz attempted"
        FLASHCARDS_GENERATED = "flashcards_generated", "Flashcards generated"
        FLASHCARD_REVIEWED = "flashcard_reviewed", "Flashcard reviewed"
        VIVA_GENERATED = "viva_generated", "Viva questions generated"
        GLOSSARY_GENERATED = "glossary_generated", "Glossary generated"
        ANSWER_FEEDBACK = "answer_feedback", "Written answer evaluated"
        WEB_SEARCH = "web_search", "Web search fallback used"
        EXPORT = "export", "Content exported"
        EMAIL_VERIFIED = "email_verified", "Email address verified"
        AI_CALL = "ai_call", "AI model usage"

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="usage_events",
    )
    course = models.ForeignKey(
        "courses.Course",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="usage_events",
    )
    event_type = models.CharField(max_length=40, choices=EventType.choices)
    description = models.CharField(max_length=255, blank=True)
    metadata = models.JSONField(default=dict, blank=True)
    # AI accounting (filled for events that called a model; zero otherwise).
    ai_model = models.CharField(max_length=64, blank=True, default="")
    tokens_in = models.PositiveIntegerField(default=0)
    tokens_out = models.PositiveIntegerField(default=0)
    cost_usd = models.DecimalField(max_digits=12, decimal_places=6, default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["user", "-created_at"]),
            models.Index(fields=["event_type"]),
            models.Index(fields=["user", "event_type", "created_at"], name="core_usage_quota_idx"),
            models.Index(fields=["created_at"], name="core_usage_created_idx"),
        ]
        verbose_name_plural = "usage events"

    def __str__(self):
        return f"{self.user} - {self.get_event_type_display()} ({self.created_at:%Y-%m-%d %H:%M})"


class AIQuotaOverride(models.Model):
    """Per-user changes to the daily AI quota.

    A limit left empty falls back to the site default
    (``AI_DAILY_QUESTION_LIMIT`` and friends).  ``reset_at`` restarts the
    count for today: usage recorded before it is not counted against the
    current day.
    """

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="ai_quota_override",
    )
    daily_question_limit = models.PositiveIntegerField(
        null=True, blank=True, help_text="Tutor questions per day. Empty = site default."
    )
    daily_generation_limit = models.PositiveIntegerField(
        null=True, blank=True, help_text="Summaries, quizzes, flashcards... per day. Empty = site default."
    )
    daily_cost_limit_usd = models.DecimalField(
        max_digits=10, decimal_places=4, null=True, blank=True,
        help_text="Model spend per day in USD. Empty = site default.",
    )
    reason = models.CharField(max_length=255, blank=True)
    reset_at = models.DateTimeField(
        null=True, blank=True,
        help_text="Usage before this moment is not counted against today's quota.",
    )
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "AI quota override"
        verbose_name_plural = "AI quota overrides"

    def __str__(self):
        return f"AI quota override for {self.user}"


class AISpendAlert(models.Model):
    """One row per day on which the platform's AI spend crossed the budget.

    The unique date is the guard that keeps the alert email to one per day
    even when several worker processes cross the budget at the same time.
    """

    date = models.DateField(unique=True)
    cost_usd = models.DecimalField(max_digits=12, decimal_places=6)
    budget_usd = models.DecimalField(max_digits=12, decimal_places=6)
    recipients = models.PositiveSmallIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-date"]
        verbose_name = "AI spend alert"
        verbose_name_plural = "AI spend alerts"

    def __str__(self):
        return f"AI spend ${self.cost_usd} on {self.date} (budget ${self.budget_usd})"
