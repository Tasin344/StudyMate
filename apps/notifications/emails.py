"""Notification emails and their signed one-click unsubscribe links."""

from __future__ import annotations

import logging
from urllib.parse import quote

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core import signing
from django.core.exceptions import ValidationError
from django.core.mail import EmailMultiAlternatives
from django.template.loader import render_to_string

from .models import Notification, NotificationPreference

logger = logging.getLogger("studymate.notifications")

#: Keeps unsubscribe tokens apart from every other signed value.
UNSUBSCRIBE_SALT = "notifications.unsubscribe"

#: Unsubscribe categories -> the preference flags they switch off.
CATEGORIES = {
    "deadline": ("deadline reminder emails", ("email_deadline_reminders",)),
    "weekly": ("weekly progress emails", ("weekly_progress_email",)),
    "all": ("all StudyMate notification emails", ("email_deadline_reminders", "weekly_progress_email")),
}

#: The category an email of each kind belongs to.
KIND_CATEGORY = {Notification.Kind.DEADLINE: "deadline", Notification.Kind.WEEKLY: "weekly"}


def site_base() -> str:
    """Public origin for links in emails/pushes sent outside a request."""
    base = getattr(settings, "SITE_URL", "") or ""
    if not base and settings.DEBUG:
        base = "http://127.0.0.1:8000"
    return base.rstrip("/")


def spa_link(route: str) -> str:
    """Absolute link to a hash route (``#/planner``)."""
    route = route or "#/notifications"
    return f"{site_base()}/{route}"


def make_unsubscribe_token(user, category: str) -> str:
    if category not in CATEGORIES:
        raise ValueError(f"unknown unsubscribe category {category!r}")
    return signing.dumps({"u": str(user.pk), "c": category}, salt=UNSUBSCRIBE_SALT)


def read_unsubscribe_token(token: str):
    """``(user, category)`` for a valid token, else ``None``.

    Tokens do not expire: an unsubscribe link in an old email must keep
    working.  They are bound to one account and one category.
    """
    if not isinstance(token, str) or not token or len(token) > 500:
        return None
    try:
        payload = signing.loads(token, salt=UNSUBSCRIBE_SALT)
    except signing.BadSignature:
        return None
    if not isinstance(payload, dict) or payload.get("c") not in CATEGORIES:
        return None
    User = get_user_model()
    try:
        user = User._default_manager.get(pk=payload.get("u"), is_active=True)
    except (User.DoesNotExist, ValidationError, ValueError, TypeError):
        return None
    return user, payload["c"]


def set_email_subscription(user, category: str, subscribed: bool) -> NotificationPreference:
    pref = NotificationPreference.for_user(user)
    fields = CATEGORIES[category][1]
    for field in fields:
        setattr(pref, field, subscribed)
    pref.save(update_fields=[*fields, "updated_at"])
    return pref


def unsubscribe_links(user, category: str) -> dict:
    token = make_unsubscribe_token(user, category)
    all_token = token if category == "all" else make_unsubscribe_token(user, "all")
    return {
        "page": spa_link(f"#/unsubscribe/{token}"),
        "page_all": spa_link(f"#/unsubscribe/{all_token}"),
        "one_click": f"{site_base()}/api/notifications/unsubscribe/?token={quote(token)}",
    }


def _first_name(user) -> str:
    name = (getattr(user, "full_name", "") or "").strip()
    return name.split()[0] if name else user.username


def send_notification_email(notification: Notification) -> bool:
    """Render and send the email for ``notification``; False on failure."""
    user = notification.user
    category = KIND_CATEGORY.get(notification.kind, "all")
    links = unsubscribe_links(user, category)
    template = "weekly" if notification.kind == Notification.Kind.WEEKLY else "reminder"
    context = {
        "notification": notification,
        "data": notification.data or {},
        "first_name": _first_name(user),
        "action_url": spa_link(notification.url),
        "action_label": (notification.data or {}).get("action_label") or "Open StudyMate",
        "preferences_url": spa_link("#/notifications"),
        "unsubscribe_url": links["page"],
        "unsubscribe_all_url": links["page_all"],
        "category_label": CATEGORIES[category][0],
        "site_url": site_base() or "/",
    }
    try:
        text = render_to_string(f"notifications/email/{template}.txt", context)
        html = render_to_string(f"notifications/email/{template}.html", context)
        message = EmailMultiAlternatives(
            subject=(notification.data or {}).get("email_subject") or notification.title,
            body=text,
            to=[user.email],
            headers={
                "List-Unsubscribe": f"<{links['one_click']}>",
                "List-Unsubscribe-Post": "List-Unsubscribe=One-Click",
                "Auto-Submitted": "auto-generated",
            },
        )
        message.attach_alternative(html, "text/html")
        message.send(fail_silently=False)
    except Exception as exc:  # noqa: BLE001 - a mail outage must not break the job
        logger.warning("Could not email notification %s: %s", notification.pk, exc)
        return False
    return True
