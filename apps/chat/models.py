"""Chat models: sessions, messages, citations and feedback."""

from __future__ import annotations

import uuid

from django.conf import settings
from django.db import models


class ChatSession(models.Model):
    """A conversation thread between a student and the AI tutor."""

    class AnswerStyle(models.TextChoices):
        SIMPLE = "simple", "Simple"
        DETAILED = "detailed", "Detailed"
        EXAM = "exam", "Exam-oriented"
        HINT = "hint", "Hints (Socratic)"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="chat_sessions",
    )
    course = models.ForeignKey(
        "courses.Course",
        on_delete=models.CASCADE,
        related_name="chat_sessions",
    )
    title = models.CharField(max_length=200, blank=True)
    answer_style = models.CharField(
        max_length=20,
        choices=AnswerStyle.choices,
        default=AnswerStyle.SIMPLE,
    )
    language = models.CharField(
        max_length=10,
        choices=[("en", "English"), ("bn", "Bangla")],
        default="en",
    )
    is_archived = models.BooleanField(default=False)
    strict_mode = models.BooleanField(
        default=False,
        help_text="Keep only what the material supports: unsupported sentences are rewritten or dropped.",
    )
    #: Read with the tutor: the document this chat belongs to in the reader's tutor panel
    #: (one per student and document, POST /api/chats/reading/). It stays a normal chat of
    #: the course, listed with the others; deleting the document keeps the conversation.
    document = models.ForeignKey(
        "documents.Document",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="reading_chats",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-updated_at"]
        indexes = [models.Index(fields=["user", "course"]), models.Index(fields=["user", "course", "-updated_at"])]

    def __str__(self) -> str:
        return self.title or f"Session {str(self.id)[:8]}"

    def save(self, *args, **kwargs):
        if not self.title:
            self.title = "New chat"
        super().save(*args, **kwargs)

    @property
    def message_count(self) -> int:
        return self.messages.filter(role=Message.Role.USER).count()


class Message(models.Model):
    """One message in a chat session."""

    class Role(models.TextChoices):
        USER = "user", "User"
        ASSISTANT = "assistant", "Assistant"
        SYSTEM = "system", "System"

    class AnswerStatus(models.TextChoices):
        GROUNDED = "grounded", "Grounded"
        NOT_FOUND = "not_found", "Not found in material"
        WEB_SOURCE = "web_source", "From web sources"
        ERROR = "error", "Error"
        #: Small talk ("are you there?", "thanks"): a reply, not an answer.
        CONVERSATION = "conversation", "Conversation"
        #: The questions of an uploaded paper, worked out by the model (apps/api/chat_solve.py).
        SOLUTION = "solution", "Worked solution"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    session = models.ForeignKey(
        ChatSession,
        on_delete=models.CASCADE,
        related_name="messages",
    )
    role = models.CharField(max_length=20, choices=Role.choices)
    content = models.TextField(blank=True)
    answer_status = models.CharField(
        max_length=20,
        choices=AnswerStatus.choices,
        blank=True,
    )
    answer_style = models.CharField(max_length=20, blank=True)
    language = models.CharField(max_length=10, default="en")
    top_similarity = models.FloatField(
        default=0.0,
        help_text="Similarity of the best retrieved chunk, 0-1.",
    )
    latency_ms = models.PositiveIntegerField(default=0)
    model_used = models.CharField(max_length=80, blank=True)
    retrieval_trace = models.JSONField(
        default=dict,
        blank=True,
        help_text="Per-request retrieval trace: candidate chunks, scores, latency.",
    )
    prompt_version = models.CharField(max_length=40, blank=True, default="")
    prompt_tokens = models.PositiveIntegerField(default=0)
    response_tokens = models.PositiveIntegerField(default=0)
    web_results = models.JSONField(default=list, blank=True)
    metadata = models.JSONField(
        default=dict,
        blank=True,
        help_text="Per-answer flags, e.g. injection_detected for suspicious source material.",
    )
    grounding_score = models.FloatField(
        null=True,
        blank=True,
        help_text="Share of the answer's sentences the material supports (0-1); empty if not checked.",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at"]
        indexes = [models.Index(fields=["session", "created_at"])]

    def __str__(self) -> str:
        return f"{self.role}: {self.content[:50]}"


class Citation(models.Model):
    """A source reference attached to an assistant answer.

    ``chunk_id`` links back to the retrieved chunk so the citation preview can
    show the original passage; ``page_number``/``document_title`` are denormalised
    so citations survive even if the source document is later removed.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    message = models.ForeignKey(
        Message,
        on_delete=models.CASCADE,
        related_name="citations",
    )
    chunk = models.ForeignKey(
        "documents.Chunk",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="citations",
    )
    document = models.ForeignKey(
        "documents.Document",
        on_delete=models.CASCADE,
        related_name="citations",
    )
    document_title = models.CharField(max_length=255)
    page_number = models.PositiveIntegerField(default=1)
    page_label = models.CharField(max_length=32, default="Page")
    snippet = models.TextField(blank=True, help_text="Excerpt of the retrieved passage.")
    similarity = models.FloatField(default=0.0)
    order = models.PositiveSmallIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["order"]
        indexes = [models.Index(fields=["message"])]

    def __str__(self) -> str:
        return f"{self.document_title} {self.page_label} {self.page_number}"

    @property
    def reference(self) -> str:
        return f"{self.document_title} · {self.page_label} {self.page_number}"


class MessageFeedback(models.Model):
    """Thumbs up/down on an assistant answer."""

    class Rating(models.TextChoices):
        HELPFUL = "helpful", "Helpful"
        NOT_HELPFUL = "not_helpful", "Not helpful"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    message = models.OneToOneField(
        Message,
        on_delete=models.CASCADE,
        related_name="feedback",
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="feedbacks",
    )
    rating = models.CharField(max_length=20, choices=Rating.choices)
    comment = models.CharField(max_length=500, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return f"{self.user} - {self.rating}"
