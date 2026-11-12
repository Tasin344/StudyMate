"""Web push delivery (VAPID, via pywebpush)."""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass

from django.conf import settings
from django.db.models import F
from django.utils import timezone
from pywebpush import WebPushException, webpush

from .models import PushSubscription

logger = logging.getLogger("studymate.notifications")

#: Push services answer these when a subscription is gone for good.
GONE_STATUSES = {404, 410}
URGENCIES = {"very-low", "low", "normal", "high"}


@dataclass
class PushResult:
    attempted: int = 0
    sent: int = 0
    removed: int = 0


def push_enabled() -> bool:
    return bool(settings.VAPID_PUBLIC_KEY and settings.VAPID_PRIVATE_KEY)


def send_to_subscription(sub: PushSubscription, payload: dict, *, ttl: int, urgency: str) -> str:
    """Deliver ``payload`` to one device: ``"sent"``, ``"removed"`` or ``"failed"``."""
    try:
        webpush(
            subscription_info={"endpoint": sub.endpoint, "keys": {"p256dh": sub.p256dh, "auth": sub.auth}},
            data=json.dumps(payload),
            vapid_private_key=settings.VAPID_PRIVATE_KEY,
            # pywebpush mutates the claims (adds aud/exp), so pass a fresh dict.
            vapid_claims={"sub": settings.VAPID_SUBJECT},
            ttl=max(0, int(ttl)),
            headers={"Urgency": urgency if urgency in URGENCIES else "normal"},
            timeout=settings.NOTIFICATIONS_PUSH_TIMEOUT,
        )
    except WebPushException as exc:
        status = getattr(getattr(exc, "response", None), "status_code", None)
        if status in GONE_STATUSES:
            logger.info("Push subscription %s is gone (%s); removed.", sub.pk, status)
            sub.delete()
            return "removed"
        logger.warning("Push to subscription %s failed (%s): %s", sub.pk, status, exc)
        return _count_failure(sub)
    except Exception as exc:  # noqa: BLE001 - network errors, malformed keys
        logger.warning("Push to subscription %s failed: %s", sub.pk, exc)
        return _count_failure(sub)

    PushSubscription.objects.filter(pk=sub.pk).update(last_success_at=timezone.now(), failure_count=0)
    return "sent"


def _count_failure(sub: PushSubscription) -> str:
    PushSubscription.objects.filter(pk=sub.pk).update(failure_count=F("failure_count") + 1)
    failures = (
        PushSubscription.objects.filter(pk=sub.pk).values_list("failure_count", flat=True).first() or 0
    )
    if failures >= settings.NOTIFICATIONS_PUSH_MAX_FAILURES:
        logger.info("Push subscription %s failed %s times in a row; removed.", sub.pk, failures)
        PushSubscription.objects.filter(pk=sub.pk).delete()
        return "removed"
    return "failed"


def send_push_to_user(user, payload: dict, *, ttl: int = 12 * 3600, urgency: str = "normal") -> PushResult:
    """Deliver ``payload`` to every device of ``user``."""
    result = PushResult()
    if not push_enabled():
        return result
    for sub in list(PushSubscription.objects.filter(user=user)):
        result.attempted += 1
        outcome = send_to_subscription(sub, payload, ttl=ttl, urgency=urgency)
        if outcome == "sent":
            result.sent += 1
        elif outcome == "removed":
            result.removed += 1
    return result
