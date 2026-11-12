"""Support inbox and audit helpers shared by the support and staff APIs."""

from __future__ import annotations

import logging

from django.core.mail import send_mail
from django.template.loader import render_to_string

from .models import StaffAuditLog, SupportTicket

logger = logging.getLogger(__name__)


def record_staff_action(request, action: str, target, metadata: dict | None = None) -> StaffAuditLog:
    """Write the audit entry for one staff change made through ``request``.

    ``target`` is the changed model instance; its type, primary key and
    ``str()`` are stored so the entry stays readable after the row is gone.
    """
    from apps.api.throttling import _client_address

    actor = request.user if request.user.is_authenticated else None
    ip = _client_address(request)
    return StaffAuditLog.objects.create(
        actor=actor,
        actor_repr=actor.get_username() if actor else "",
        action=action,
        target_type=target._meta.label_lower,
        target_id=str(target.pk),
        target_repr=str(target)[:255],
        metadata=metadata or {},
        ip=ip if ip and ip != "unknown" else None,
    )


def send_reply_email(ticket: SupportTicket) -> bool:
    """Email the staff reply of ``ticket`` to the user who opened it.

    Returns True when the mail backend accepted the message.  A mail server
    that is down must not lose the reply (it is saved and shown in the app),
    so a failure is logged and reported instead of raised.
    """
    user = ticket.user
    if not user.email:
        return False
    try:
        body = render_to_string(
            "support/reply_email.txt", {"ticket": ticket, "user": user}
        )
        send_mail(
            subject=f"Re: {ticket.subject} [StudyMate support #{ticket.pk}]",
            message=body,
            from_email=None,
            recipient_list=[user.email],
            fail_silently=False,
        )
    except Exception as exc:  # noqa: BLE001 - any backend failure is reported, not raised
        logger.warning("Could not email the reply to support ticket %s: %s", ticket.pk, exc)
        return False
    return True
