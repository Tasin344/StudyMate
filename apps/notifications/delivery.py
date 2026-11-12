"""Create notifications and deliver them by email / web push.

``create_notification`` is the one entry point for every producer (the
scheduled jobs, the test button, other apps).  It is idempotent on
``(user, dedupe_key)``, always writes the in-app entry, and hands email/push
over right away - or, inside the user's quiet hours, leaves them pending
until ``deliver_deferred`` picks them up after the quiet hours end.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta

from django.db import IntegrityError, transaction
from django.db.models import Q
from django.utils import timezone

from apps.accounts.services import is_email_verified

from .emails import send_notification_email
from .models import Notification, NotificationPreference
from .push import push_enabled, send_push_to_user
from .schedule import in_quiet_hours, quiet_hours_end

logger = logging.getLogger("studymate.notifications")

Kind = Notification.Kind
Delivery = Notification.Delivery

#: Which preference flag allows each kind on each channel.  ``None`` means
#: "always, if the channel is available"; a missing kind is never sent.
EMAIL_FLAGS = {Kind.DEADLINE: "email_deadline_reminders", Kind.WEEKLY: "weekly_progress_email"}
PUSH_FLAGS = {
    Kind.DEADLINE: "push_deadline_reminders",
    Kind.REVIEW: "daily_review_nudge",
    Kind.SYSTEM: None,
    Kind.SUPPORT: None,
}

DEFERRED_BATCH = 500


def _allowed(flags: dict, pref, kind: str) -> bool:
    if kind not in flags:
        return False
    flag = flags[kind]
    return flag is None or bool(getattr(pref, flag))


def wants_email(pref, kind: str) -> bool:
    return _allowed(EMAIL_FLAGS, pref, kind)


def wants_push(pref, kind: str) -> bool:
    return _allowed(PUSH_FLAGS, pref, kind)


def preferences_for(user_ids) -> dict:
    """Preferences by user id; unsaved defaults for users without a row."""
    prefs = {p.user_id: p for p in NotificationPreference.objects.filter(user_id__in=list(user_ids))}
    return {uid: prefs.get(uid) or NotificationPreference(user_id=uid) for uid in user_ids}


def validate_url(url: str) -> str:
    if url and not url.startswith("#/"):
        raise ValueError("Notification urls are SPA hash routes such as '#/planner'.")
    return url


def create_notification(
    user,
    *,
    kind: str,
    title: str,
    dedupe_key: str,
    body: str = "",
    url: str = "",
    data: dict | None = None,
    expires_at: datetime | None = None,
    email: bool | None = None,
    push: bool | None = None,
    respect_quiet_hours: bool = True,
    force_unread: bool = False,
    pref: NotificationPreference | None = None,
    now: datetime | None = None,
) -> Notification | None:
    """Write the in-app notification and deliver it; ``None`` if it exists.

    Args:
        email / push: ``None`` follows the user's preferences for ``kind``;
            a bool overrides them (the channel must still be available).
        respect_quiet_hours: False delivers email/push immediately.
        force_unread: keep it unread even when in-app alerts are off.
    """
    now = now or timezone.now()
    pref = pref or NotificationPreference.for_user(user)
    validate_url(url)
    want_email = wants_email(pref, kind) if email is None else email
    want_push = wants_push(pref, kind) if push is None else push
    deliver_after = None
    if (want_email or want_push) and respect_quiet_hours and in_quiet_hours(pref, now):
        deliver_after = quiet_hours_end(pref, now)
    try:
        with transaction.atomic():
            notification = Notification.objects.create(
                user=user,
                kind=kind,
                title=title[:200],
                body=body[:2000],
                url=url,
                dedupe_key=dedupe_key[:191],
                data=data or {},
                email_status=Delivery.PENDING if want_email else Delivery.NONE,
                push_status=Delivery.PENDING if want_push else Delivery.NONE,
                deliver_after=deliver_after,
                expires_at=expires_at,
                read_at=None if (pref.in_app or force_unread) else now,
            )
    except IntegrityError:
        return None
    if deliver_after is None:
        deliver(notification, now=now)
    return notification


def _claim(notification: Notification, field: str) -> bool:
    """Atomically move a channel from pending to sending (one worker wins)."""
    claimed = Notification.objects.filter(pk=notification.pk, **{field: Delivery.PENDING}).update(
        **{field: Delivery.SENDING}
    )
    return claimed == 1


def _finish(notification: Notification, field: str, status: str) -> None:
    Notification.objects.filter(pk=notification.pk).update(**{field: status})
    setattr(notification, field, status)


def _skip_pending(notification: Notification) -> None:
    for field in ("email_status", "push_status"):
        if getattr(notification, field) == Delivery.PENDING:
            Notification.objects.filter(pk=notification.pk, **{field: Delivery.PENDING}).update(
                **{field: Delivery.SKIPPED}
            )
            setattr(notification, field, Delivery.SKIPPED)


def push_payload(notification: Notification) -> dict:
    return {
        "id": str(notification.pk),
        "title": notification.title,
        "body": notification.body,
        "url": "/" + (notification.url or "#/notifications"),
        "tag": notification.dedupe_key,
        "kind": notification.kind,
    }


def push_options(notification: Notification, now: datetime) -> dict:
    """TTL and urgency: a reminder is useless once the item is due."""
    ttl = 12 * 3600
    if notification.expires_at:
        ttl = int((notification.expires_at - now).total_seconds())
    ttl = max(60, min(ttl, 24 * 3600))
    urgency = "normal"
    if notification.kind == Kind.DEADLINE and (notification.data or {}).get("window") == "1h":
        urgency = "high"
    elif notification.kind == Kind.REVIEW:
        urgency = "low"
    return {"ttl": ttl, "urgency": urgency}


def deliver(notification: Notification, *, now: datetime | None = None, deferred: bool = False) -> None:
    """Send the pending email/push of ``notification``.

    A deferred delivery re-checks the current preferences and quiet hours:
    the user may have turned a channel off or moved their quiet hours since.
    """
    now = now or timezone.now()
    if Delivery.PENDING not in (notification.email_status, notification.push_status):
        return
    if notification.expires_at and notification.expires_at <= now:
        _skip_pending(notification)
        return
    user = notification.user
    if deferred:
        pref = NotificationPreference.for_user(user)
        if in_quiet_hours(pref, now):
            Notification.objects.filter(pk=notification.pk).update(deliver_after=quiet_hours_end(pref, now))
            return
        if notification.email_status == Delivery.PENDING and not wants_email(pref, notification.kind):
            _finish(notification, "email_status", Delivery.SKIPPED)
        if notification.push_status == Delivery.PENDING and not wants_push(pref, notification.kind):
            _finish(notification, "push_status", Delivery.SKIPPED)

    if notification.email_status == Delivery.PENDING and _claim(notification, "email_status"):
        status = Delivery.SKIPPED
        if user.is_active and user.email and is_email_verified(user):
            status = Delivery.SENT if send_notification_email(notification) else Delivery.FAILED
        _finish(notification, "email_status", status)

    if notification.push_status == Delivery.PENDING and _claim(notification, "push_status"):
        status = Delivery.SKIPPED
        if user.is_active and push_enabled():
            result = send_push_to_user(user, push_payload(notification), **push_options(notification, now))
            if result.sent:
                status = Delivery.SENT
            elif result.attempted > result.removed:
                status = Delivery.FAILED
        _finish(notification, "push_status", status)


def deliver_deferred(now: datetime | None = None) -> int:
    """Deliver email/push held back by quiet hours; returns how many were due."""
    now = now or timezone.now()
    # Rows created a moment ago are being delivered by their producer.
    settled = now - timedelta(minutes=2)
    due = (
        Notification.objects.filter(Q(email_status=Delivery.PENDING) | Q(push_status=Delivery.PENDING))
        .filter(Q(deliver_after__lte=now) | Q(deliver_after__isnull=True, created_at__lte=settled))
        .select_related("user")
        .order_by("created_at")[:DEFERRED_BATCH]
    )
    count = 0
    for notification in due:
        count += 1
        try:
            deliver(notification, now=now, deferred=True)
        except Exception:  # noqa: BLE001 - one bad row must not stop the batch
            logger.exception("Deferred delivery of notification %s failed", notification.pk)
    return count


def prune(now: datetime | None = None, days: int | None = None) -> int:
    """Delete read notifications older than the retention period."""
    from django.conf import settings

    days = settings.NOTIFICATIONS_RETENTION_DAYS if days is None else days
    if not days:
        return 0
    now = now or timezone.now()
    deleted, _ = Notification.objects.filter(
        created_at__lt=now - timedelta(days=days), read_at__isnull=False
    ).delete()
    return deleted

