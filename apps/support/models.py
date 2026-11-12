"""Support inbox and staff audit trail.

``SupportTicket`` is what a student sends from "Help & feedback"; staff
answer it from the console and the answer is emailed back and shown in the
app.  ``StaffAuditLog`` is the append-only record of every change a staff
member makes through the staff API.
"""

from __future__ import annotations

from django.conf import settings
from django.db import models


class SupportTicket(models.Model):
    """A question, bug report or piece of feedback from a user."""

    class Category(models.TextChoices):
        BUG = "bug", "Bug"
        FEEDBACK = "feedback", "Feedback"
        CONTENT = "content", "Content"
        ACCOUNT = "account", "Account"
        OTHER = "other", "Other"

    class Status(models.TextChoices):
        OPEN = "open", "Open"
        IN_PROGRESS = "in_progress", "In progress"
        RESOLVED = "resolved", "Resolved"
        CLOSED = "closed", "Closed"

    #: Statuses that still need staff attention.
    UNRESOLVED = (Status.OPEN, Status.IN_PROGRESS)

    SUBJECT_MAX = 150
    MESSAGE_MAX = 5000
    REPLY_MAX = 5000

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="support_tickets",
    )
    category = models.CharField(
        max_length=20, choices=Category.choices, default=Category.OTHER
    )
    subject = models.CharField(max_length=SUBJECT_MAX)
    message = models.TextField(max_length=MESSAGE_MAX)
    page_url = models.CharField(max_length=500, blank=True)
    user_agent = models.CharField(max_length=300, blank=True)
    status = models.CharField(
        max_length=20, choices=Status.choices, default=Status.OPEN
    )
    staff_reply = models.TextField(blank=True, max_length=REPLY_MAX)
    replied_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="support_replies",
    )
    replied_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["user", "-created_at"], name="support_ticket_user_idx"),
            models.Index(fields=["status", "-created_at"], name="support_ticket_status_idx"),
        ]

    def __str__(self) -> str:
        return f"#{self.pk} {self.subject}"


class StaffAuditLog(models.Model):
    """One change made by a staff member through the staff API."""

    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="staff_audit_entries",
    )
    # Kept so the entry still says who acted after the account is deleted.
    actor_repr = models.CharField(max_length=150, blank=True)
    action = models.CharField(max_length=64)
    target_type = models.CharField(max_length=64)
    target_id = models.CharField(max_length=64, blank=True)
    target_repr = models.CharField(max_length=255, blank=True)
    metadata = models.JSONField(default=dict, blank=True)
    ip = models.GenericIPAddressField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["-created_at"], name="staff_audit_created_idx"),
            models.Index(fields=["actor", "-created_at"], name="staff_audit_actor_idx"),
            models.Index(fields=["target_type", "target_id"], name="staff_audit_target_idx"),
            models.Index(fields=["action", "-created_at"], name="staff_audit_action_idx"),
        ]
        verbose_name = "staff audit log entry"
        verbose_name_plural = "staff audit log"

    def __str__(self) -> str:
        return f"{self.actor_repr or 'unknown'}: {self.action} {self.target_repr}"
