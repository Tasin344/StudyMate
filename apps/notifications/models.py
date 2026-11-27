"""Notifications: per-user preferences, the in-app inbox, push devices.

A ``Notification`` row is written for every reminder, nudge and digest.  It
is the in-app inbox entry *and* the delivery ledger: the unique
``(user, dedupe_key)`` pair makes every scheduled job idempotent, and the
``email_status`` / ``push_status`` fields track the outside channels, which
may be deferred until the user's quiet hours end.
"""

from __future__ import annotations

import hashlib
import uuid
from zoneinfo import ZoneInfo

from django.conf import settings
from django.db import models


def default_timezone() -> str:
    return settings.TIME_ZONE


class NotificationPreference(models.Model):
    """How and when one user wants to be notified (created lazily)."""

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="notification_preference",
    )
    email_deadline_reminders = models.BooleanField(default=True)
    push_deadline_reminders = models.BooleanField(default=True)
    in_app = models.BooleanField(
        default=True, help_text="Off: new notifications arrive already read (no badge)."
    )
    daily_review_nudge = models.BooleanField(default=True)
    weekly_progress_email = models.BooleanField(default=True)
    quiet_hours_start = models.TimeField(null=True, blank=True)
    quiet_hours_end = models.TimeField(null=True, blank=True)
    timezone = models.CharField(max_length=64, default=default_timezone)
    timezone_auto = models.BooleanField(
        default=True, help_text="Follow the timezone of the user's device."
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "notification preference"

    def __str__(self) -> str:
        return f"Notification preferences of {self.user}"

    @classmethod
    def for_user(cls, user) -> "NotificationPreference":
        pref, _ = cls.objects.get_or_create(user=user)
        return pref

    @property
    def tzinfo(self) -> ZoneInfo:
        """The user's zone; an unknown name falls back to the site zone."""
        from apps.core.timezones import zone_or_site

        return zone_or_site(self.timezone)

    @property
    def has_quiet_hours(self) -> bool:
        return (
            self.quiet_hours_start is not None
            and self.quiet_hours_end is not None
            and self.quiet_hours_start != self.quiet_hours_end
        )


class Notification(models.Model):
    """One entry of a user's inbox, plus its email/push delivery state."""

    class Kind(models.TextChoices):
        DEADLINE = "deadline", "Deadline reminder"
        REVIEW = "review", "Review nudge"
        WEEKLY = "weekly", "Weekly progress"
        SYSTEM = "system", "System"
        SUPPORT = "support", "Support"

    class Delivery(models.TextChoices):
        NONE = "none", "Not requested"
        PENDING = "pending", "Pending"
        SENDING = "sending", "Sending"
        SENT = "sent", "Sent"
        SKIPPED = "skipped", "Skipped"
        FAILED = "failed", "Failed"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="notifications"
    )
    kind = models.CharField(max_length=20, choices=Kind.choices, default=Kind.SYSTEM)
    title = models.CharField(max_length=200)
    body = models.TextField(blank=True, max_length=2000)
    url = models.CharField(max_length=300, blank=True, help_text="SPA hash route, e.g. #/planner")
    dedupe_key = models.CharField(max_length=191)
    data = models.JSONField(default=dict, blank=True, help_text="Context for the email/push.")
    email_status = models.CharField(
        max_length=10, choices=Delivery.choices, default=Delivery.NONE
    )
    push_status = models.CharField(
        max_length=10, choices=Delivery.choices, default=Delivery.NONE
    )
    deliver_after = models.DateTimeField(
        null=True, blank=True, help_text="Email/push wait until then (quiet hours)."
    )
    expires_at = models.DateTimeField(
        null=True, blank=True, help_text="Email/push are dropped after this moment."
    )
    read_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["user", "dedupe_key"], name="notification_unique_dedupe_per_user"
            )
        ]
        indexes = [
            models.Index(fields=["user", "read_at"], name="notif_user_read_idx"),
            models.Index(fields=["user", "-created_at"], name="notif_user_created_idx"),
            models.Index(fields=["email_status", "push_status"], name="notif_delivery_idx"),
        ]

    def __str__(self) -> str:
        return f"{self.get_kind_display()}: {self.title}"

    @property
    def is_read(self) -> bool:
        return self.read_at is not None


class PushSubscription(models.Model):
    """A browser/device that accepted web push for a user."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="push_subscriptions"
    )
    # MariaDB cannot index a long unique varchar, so uniqueness of the
    # endpoint is enforced on its SHA-256 (kept in sync by ``save``).
    endpoint = models.URLField(max_length=1000)
    endpoint_hash = models.CharField(max_length=64, unique=True, editable=False)
    p256dh = models.CharField(max_length=200)
    auth = models.CharField(max_length=100)
    user_agent = models.CharField(max_length=300, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    last_success_at = models.DateTimeField(null=True, blank=True)
    failure_count = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return f"Push device of {self.user} ({self.short_endpoint})"

    @staticmethod
    def hash_endpoint(endpoint: str) -> str:
        return hashlib.sha256(endpoint.encode("utf-8")).hexdigest()

    @property
    def short_endpoint(self) -> str:
        """Origin of the push service only; the full URL is a capability."""
        from urllib.parse import urlparse

        parsed = urlparse(self.endpoint or "")
        return parsed.netloc or "?"

    def save(self, *args, **kwargs):
        self.endpoint_hash = self.hash_endpoint(self.endpoint)
        update_fields = kwargs.get("update_fields")
        if update_fields is not None and "endpoint" in update_fields:
            kwargs["update_fields"] = {*update_fields, "endpoint_hash"}
        super().save(*args, **kwargs)


class Announcement(models.Model):
    """A message staff send to every student (or everyone) from the admin console.

    Each recipient gets an in-app ``Notification`` (kind ``system``,
    ``dedupe_key`` ``announcement:<pk>``), so sending is idempotent and the
    inbox, unread badge and mark-as-read work as for any notification. No
    email or push is sent: a mass email needs the server's mail set up and
    the students' consent.
    """

    class Audience(models.TextChoices):
        STUDENTS = "students", "All students"
        EVERYONE = "everyone", "Everyone (students and staff)"

    title = models.CharField(max_length=120)
    body = models.TextField(max_length=1000, blank=True)
    url = models.CharField(max_length=300, blank=True, help_text="Optional SPA route, e.g. #/planner")
    audience = models.CharField(max_length=10, choices=Audience.choices, default=Audience.STUDENTS)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="announcements_sent",
    )
    #: The sender's username, kept when their account is gone.
    created_by_repr = models.CharField(max_length=150, blank=True)
    recipients = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return f"Announcement: {self.title}"

    @property
    def dedupe_key(self) -> str:
        return f"announcement:{self.pk}"

