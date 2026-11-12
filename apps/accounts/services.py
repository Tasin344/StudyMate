"""Signed email-verification tokens and the mail that carries them.

The user model has no ``email_verified`` flag, and adding one would mean a
migration, so a verification is recorded as a ``UsageEvent`` instead.  The
token itself is signed and timestamped: only the account it was issued for
can use it, and only for a limited time.
"""

from __future__ import annotations

import logging

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core import signing
from django.core.exceptions import ValidationError
from django.core.mail import send_mail
from django.template.loader import render_to_string

from apps.core.models import UsageEvent

logger = logging.getLogger("studymate.accounts")

User = get_user_model()

#: The salt of the verification tokens.  It keeps them apart from every
#: other signed value in the project.
TOKEN_SALT = "accounts.verify-email"

#: How long a verification link stays usable, in seconds.
TOKEN_MAX_AGE = 3 * 24 * 60 * 60

#: The ``UsageEvent`` type that records a verified address.
EMAIL_VERIFIED_EVENT = UsageEvent.EventType.EMAIL_VERIFIED


def spa_url(request, route: str) -> str:
    """Absolute URL of a hash route of the single-page app.

    ``SITE_URL`` wins, so a deployment behind a proxy can pin its public
    address; otherwise the URL is built from the request.  Without either
    the link is relative, which is only useful in a test.
    """
    base = getattr(settings, "SITE_URL", "") or ""
    if not base and request is not None:
        base = request.build_absolute_uri("/")
    return f"{base.rstrip('/')}/#/{route.lstrip('/')}"


def issue_verification_token(user) -> str:
    """Return a signed, timestamped verification token for ``user``.

    The token carries the primary key of the user and the moment it was
    issued, so both can be checked when the link is opened.
    """
    signer = signing.TimestampSigner(salt=TOKEN_SALT)
    return signer.sign(str(user.pk))


def verify_email_token(token: str):
    """Return the user a verification token belongs to.

    Args:
        token: the token out of a verification link.

    Returns:
        The user, or ``None`` when the token is malformed, has been
        tampered with, has expired, or belongs to an account that has been
        deleted in the meantime.
    """
    signer = signing.TimestampSigner(salt=TOKEN_SALT)
    try:
        user_pk = signer.unsign(token, max_age=TOKEN_MAX_AGE)
    except signing.BadSignature:
        return None

    try:
        return User._default_manager.get(pk=user_pk)
    except (User.DoesNotExist, ValidationError, ValueError):
        return None


def is_email_verified(user) -> bool:
    """True when a verification has been recorded for ``user``."""
    return UsageEvent.objects.filter(
        user=user, event_type=EMAIL_VERIFIED_EVENT
    ).exists()


def record_email_verification(user) -> bool:
    """Record that the email address of ``user`` was verified.

    The record is written once: opening the same link twice does not write
    a second event.

    Returns:
        True when the event was written, False when the address had
        already been verified.
    """
    from django.db import transaction

    with transaction.atomic():
        locked_user = User.objects.select_for_update().get(pk=user.pk)
        if UsageEvent.objects.filter(
            user=locked_user, event_type=EMAIL_VERIFIED_EVENT
        ).exists():
            return False

        UsageEvent.objects.create(
            user=locked_user,
            event_type=EMAIL_VERIFIED_EVENT,
            description=f"Verified the email address of {locked_user.username}",
            metadata={"email": locked_user.email},
        )
        return True


def send_verification_email(user, request=None) -> bool:
    """Send the verification link of ``user`` to their address.

    Args:
        user: the account whose address is to be verified.
        request: the request the link is built from.  Without it the link
            is relative, which is only useful in a test.

    Returns:
        True when the message was handed over to the mail backend.  A mail
        server that is down must not stop a student from signing up, so a
        failure is logged instead of raised.
    """
    url = spa_url(request, f"verify/{issue_verification_token(user)}")

    try:
        body = render_to_string(
            "accounts/verify_email_email.txt",
            {"user": user, "verify_url": url},
        )
        send_mail(
            subject="Verify your StudyMate AI email address",
            message=body,
            from_email=None,
            recipient_list=[user.email],
            fail_silently=False,
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning(
            "Could not send the verification email to %s: %s", user.email, exc
        )
        return False

    return True
