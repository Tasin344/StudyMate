"""Data retention: what ``manage.py purge_inactive_data`` removes and when.

The policy (the privacy page states the same numbers):

* **Unverified accounts** - an account whose email address was never
  verified is deleted once it is ``RETENTION_UNVERIFIED_DAYS`` old *and*
  has not been used for that long, so abandoned or mistyped sign-ups do not
  linger, while somebody who is studying is never deleted from under them.
* **Inactive accounts** - an account without any activity (sign-in, use of
  the app or of an API token) for ``RETENTION_INACTIVE_DAYS`` is deleted.
  Its owner is emailed ``RETENTION_WARNING_DAYS`` before; deletion waits
  until that warning is at least ``RETENTION_WARNING_DAYS`` old, and any
  activity after the warning cancels it.
* **Tutor chats** - with ``RETENTION_CHAT_DAYS`` > 0, chat messages older
  than that are deleted (0 keeps them).

Staff and superuser accounts are never touched.
"""

from __future__ import annotations

import datetime as dt
import logging
from dataclasses import dataclass, field

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.mail import send_mail
from django.db.models import Exists, Max, OuterRef, Q
from django.template.loader import render_to_string
from django.utils import timezone

from apps.core.models import UsageEvent

from .lifecycle import delete_account
from .services import EMAIL_VERIFIED_EVENT

logger = logging.getLogger("studymate.accounts")

User = get_user_model()


@dataclass
class RetentionPolicy:
    unverified_days: int
    inactive_days: int
    warning_days: int
    chat_days: int

    @classmethod
    def from_settings(cls) -> "RetentionPolicy":
        return cls(
            unverified_days=max(1, int(getattr(settings, "RETENTION_UNVERIFIED_DAYS", 30))),
            inactive_days=max(1, int(getattr(settings, "RETENTION_INACTIVE_DAYS", 730))),
            warning_days=max(0, int(getattr(settings, "RETENTION_WARNING_DAYS", 30))),
            chat_days=max(0, int(getattr(settings, "RETENTION_CHAT_DAYS", 0))),
        )


@dataclass
class RetentionReport:
    apply: bool
    unverified_deleted: list[str] = field(default_factory=list)
    inactive_warned: list[str] = field(default_factory=list)
    warning_failed: list[str] = field(default_factory=list)
    inactive_deleted: list[str] = field(default_factory=list)
    chat_messages_deleted: int = 0
    chat_sessions_deleted: int = 0


def _regular_users():
    return User._default_manager.filter(is_staff=False, is_superuser=False)


def last_activity(user) -> dt.datetime:
    """The latest sign of life of an account (sign-up counts as one)."""
    moments = [user.date_joined]
    if user.last_login:
        moments.append(user.last_login)
    if user.last_active_date:
        moments.append(
            timezone.make_aware(
                dt.datetime.combine(user.last_active_date, dt.time.max),
                timezone.get_default_timezone(),
            )
        )
    token_used = getattr(user, "last_token_use", None)
    if token_used:
        moments.append(token_used)
    return max(moments)


def _idle_since(cutoff: dt.datetime):
    """Accounts with no recorded activity after ``cutoff``."""
    return (
        _regular_users()
        .filter(date_joined__lte=cutoff)
        .filter(Q(last_login__isnull=True) | Q(last_login__lte=cutoff))
        .filter(Q(last_active_date__isnull=True) | Q(last_active_date__lt=cutoff.date()))
        .annotate(last_token_use=Max("api_tokens__last_used_at"))
        .filter(Q(last_token_use__isnull=True) | Q(last_token_use__lte=cutoff))
    )


def unverified_candidates(policy: RetentionPolicy, now: dt.datetime):
    cutoff = now - dt.timedelta(days=policy.unverified_days)
    verified = UsageEvent.objects.filter(user=OuterRef("pk"), event_type=EMAIL_VERIFIED_EVENT)
    return _idle_since(cutoff).filter(~Exists(verified)).order_by("date_joined")


def inactive_candidates(policy: RetentionPolicy, now: dt.datetime, exclude=()):
    """``(to_warn, to_delete)`` lists of inactive accounts."""
    warn_cutoff = now - dt.timedelta(days=max(policy.inactive_days - policy.warning_days, 1))
    delete_cutoff = now - dt.timedelta(days=policy.inactive_days)
    warned_long_enough = now - dt.timedelta(days=policy.warning_days)

    to_warn, to_delete = [], []
    idle = _idle_since(warn_cutoff).exclude(pk__in=list(exclude)).order_by("date_joined")
    for user in idle.iterator():
        seen = last_activity(user)
        if seen > warn_cutoff:
            continue
        warned = user.inactivity_warning_sent_at
        warning_valid = warned is not None and warned >= seen
        if not warning_valid:
            to_warn.append(user)
        elif seen <= delete_cutoff and warned <= warned_long_enough:
            to_delete.append(user)
    return to_warn, to_delete


def send_inactivity_warning(user, policy: RetentionPolicy, now: dt.datetime) -> bool:
    deletion_date = max(
        last_activity(user) + dt.timedelta(days=policy.inactive_days),
        now + dt.timedelta(days=policy.warning_days),
    )
    site_url = getattr(settings, "SITE_URL", "") or ""
    body = render_to_string(
        "accounts/emails/inactivity_warning.txt",
        {
            "user": user,
            "deletion_date": timezone.localtime(deletion_date).date(),
            "inactive_days": policy.inactive_days,
            "sign_in_url": f"{site_url}/#/login" if site_url else "",
            "settings_url": f"{site_url}/#/settings" if site_url else "",
        },
    )
    try:
        send_mail(
            subject="Your StudyMate account will be deleted soon",
            message=body,
            from_email=None,
            recipient_list=[user.email],
            fail_silently=False,
        )
    except Exception as exc:  # noqa: BLE001 - retried on the next run
        logger.warning("Could not send the inactivity warning to user %s: %s", user.pk, exc)
        return False
    return True


def purge_chats(policy: RetentionPolicy, now: dt.datetime, apply: bool) -> tuple[int, int]:
    """Delete old tutor messages, and chat sessions left empty by that."""
    if policy.chat_days <= 0:
        return 0, 0
    from apps.chat.models import ChatSession, Message

    cutoff = now - dt.timedelta(days=policy.chat_days)
    regular = Q(session__user__is_staff=False, session__user__is_superuser=False)
    messages = Message.objects.filter(regular, created_at__lt=cutoff)
    newer = Message.objects.filter(session=OuterRef("pk"), created_at__gte=cutoff)
    sessions = ChatSession.objects.filter(
        user__is_staff=False, user__is_superuser=False, updated_at__lt=cutoff
    ).filter(~Exists(newer))

    message_count, session_count = messages.count(), sessions.count()
    if apply:
        messages.delete()
        sessions.delete()
    return message_count, session_count


def run_retention(*, apply: bool, now: dt.datetime | None = None,
                  policy: RetentionPolicy | None = None) -> RetentionReport:
    """Work out - and with ``apply`` carry out - the retention policy."""
    now = now or timezone.now()
    policy = policy or RetentionPolicy.from_settings()
    report = RetentionReport(apply=apply)

    unverified = list(unverified_candidates(policy, now))
    for user in unverified:
        report.unverified_deleted.append(user.username)
        if apply:
            delete_account(user)
            logger.info("Retention: deleted never-verified account %s", user.pk)

    to_warn, to_delete = inactive_candidates(policy, now, exclude=[u.pk for u in unverified])
    for user in to_warn:
        if not apply:
            report.inactive_warned.append(user.username)
            continue
        if send_inactivity_warning(user, policy, now):
            User._default_manager.filter(pk=user.pk).update(inactivity_warning_sent_at=now)
            report.inactive_warned.append(user.username)
        else:
            report.warning_failed.append(user.username)
    for user in to_delete:
        report.inactive_deleted.append(user.username)
        if apply:
            delete_account(user)
            logger.info("Retention: deleted inactive account %s", user.pk)

    report.chat_messages_deleted, report.chat_sessions_deleted = purge_chats(policy, now, apply)
    return report
