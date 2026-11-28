"""Custom user model with role-based access control."""

from __future__ import annotations

import uuid
from datetime import timedelta

from django.contrib.auth.models import AbstractUser
from django.db import models
from django.utils import timezone
from django.utils.crypto import salted_hmac


class User(AbstractUser):
    """Project user.

    Extends Django's ``AbstractUser`` with a role, a stable public id (used
    in API payloads and ChromaDB metadata so that usernames can be changed
    without breaking the vector store) and a study streak counter.
    """

    class Role(models.TextChoices):
        STUDENT = "student", "Student"
        ADMIN = "admin", "Admin"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    email = models.EmailField("email address", unique=True)
    full_name = models.CharField(max_length=150, blank=True)
    role = models.CharField(max_length=20, choices=Role.choices, default=Role.STUDENT)
    institution = models.CharField(max_length=150, blank=True)
    preferred_language = models.CharField(
        max_length=10,
        default="en",
        choices=[("en", "English"), ("bn", "Bangla")],
        help_text="Language used for AI responses.",
    )
    avatar = models.ImageField(upload_to="avatars/", blank=True, null=True)
    streak_days = models.PositiveIntegerField(default=0)
    last_active_date = models.DateField(null=True, blank=True)
    failed_login_attempts = models.PositiveIntegerField(default=0)
    locked_until = models.DateTimeField(null=True, blank=True)
    terms_accepted_at = models.DateTimeField(
        null=True,
        blank=True,
        help_text="When the Terms of Service and Privacy Policy were accepted. "
        "Empty for accounts created before acceptance was recorded.",
    )
    onboarding_dismissed_at = models.DateTimeField(
        null=True,
        blank=True,
        help_text="When the getting-started checklist was dismissed.",
    )
    session_epoch = models.PositiveIntegerField(
        default=0,
        help_text="Raised by 'sign out of all devices'; every browser session "
        "signed in under an older value stops working.",
    )
    inactivity_warning_sent_at = models.DateTimeField(
        null=True,
        blank=True,
        help_text="When the retention job last warned that this inactive "
        "account is about to be deleted.",
    )
    show_on_leaderboards = models.BooleanField(
        default=True,
        db_default=True,  # rows inserted by code that predates the field are listed too
        help_text="Listed (by first name) on the global and course leaderboards. "
        "When off, only the student sees their own rank.",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    REQUIRED_FIELDS = ["email"]

    class Meta:
        ordering = ["-date_joined"]

    def __str__(self) -> str:
        return self.username

    # -- roles ----------------------------------------------------------
    @property
    def is_admin_role(self) -> bool:
        return self.role == self.Role.ADMIN or self.is_superuser

    @property
    def display_name(self) -> str:
        return self.full_name or self.get_full_name() or self.username

    # -- sessions -------------------------------------------------------
    def _get_session_auth_hash(self, secret=None):
        """Bind browser sessions to the password *and* the session epoch.

        Django already invalidates every session when the password hash
        changes.  Raising ``session_epoch`` does the same without a password
        change, which is how "sign out of all devices" reaches sessions on
        other machines.  At epoch 0 the hash is Django's own, so existing
        sessions survive the deployment of this field.
        """
        digest = super()._get_session_auth_hash(secret=secret)
        if not self.session_epoch:
            return digest
        return salted_hmac(
            "apps.accounts.models.User.session_epoch",
            f"{digest}:{self.session_epoch}",
            secret=secret,
            algorithm="sha256",
        ).hexdigest()

    # -- activity -------------------------------------------------------
    def touch_activity(self) -> bool:
        """Update the daily streak.  Returns True when the streak advanced."""
        from django.db import transaction

        from apps.core.timezones import user_today

        today = user_today(self)  # the student's own day, as the SPA shows it
        with transaction.atomic():
            locked = type(self).objects.select_for_update().get(pk=self.pk)
            if locked.last_active_date == today:
                self.streak_days = locked.streak_days
                self.last_active_date = locked.last_active_date
                return False

            if locked.last_active_date == today - timedelta(days=1):
                locked.streak_days += 1
            else:
                locked.streak_days = 1

            locked.last_active_date = today
            locked.save(update_fields=["streak_days", "last_active_date"])

            self.streak_days = locked.streak_days
            self.last_active_date = locked.last_active_date
            return True
