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
