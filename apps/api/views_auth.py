"""Authentication and profile endpoints."""

from __future__ import annotations

from django.contrib.auth import login as django_login
from django.contrib.auth import logout as django_logout
from django.contrib.auth import get_user_model
from django.utils import timezone
from rest_framework import status
from rest_framework.decorators import api_view, permission_classes, throttle_classes
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response

from .models import ApiToken
from .throttling import AuthIpRateThrottle, CredentialRateThrottle
from .serializers import (
    ChangePasswordSerializer,
    ProfileUpdateSerializer,
    RegistrationSerializer,
    UserSerializer,
)

User = get_user_model()


def _client_ip(request) -> str | None:
    """The address of the caller, as far as we can tell.

    ``REMOTE_ADDR`` is the only source that cannot be spoofed by the
    client, so it is the one that is recorded.
    """
    address = request.META.get("REMOTE_ADDR") or None
    return address[:45] if address else None


def _issue(request, user) -> dict:
    """Give a user a fresh token and describe it."""
    token, key = ApiToken.issue(
        user,
        user_agent=request.META.get("HTTP_USER_AGENT", ""),
        ip_address=_client_ip(request),
    )
    return {
        "token": key,
        "token_prefix": token.prefix,
        "expires_at": token.expires_at,
    }


@api_view(["POST"])
@permission_classes([AllowAny])
@throttle_classes([CredentialRateThrottle, AuthIpRateThrottle])
def register_view(request):
    """Create a student account and return an auth token."""
    serializer = RegistrationSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    from django.db import IntegrityError

    try:
        user = serializer.save()
    except IntegrityError:
        return Response(
            {
                "error": {
                    "code": "duplicate_account",
                    "message": "An account with that username or email already exists.",
                }
            },
            status=status.HTTP_400_BAD_REQUEST,
        )

    # The verification link goes out the same way as it does for the web
    # form.  A mail server that is down must not stop the sign-up, so the
    # service logs the failure instead of raising.
    from apps.accounts.services import send_verification_email

    try:
        send_verification_email(user, request)
    except Exception:  # noqa: BLE001
        import logging

        logging.getLogger("studymate.accounts").exception(
            "Could not send the verification email to %s", user.email
        )

    return Response(
        {
            "user": UserSerializer(user).data,
            **_issue(request, user),
        },
        status=status.HTTP_201_CREATED,
    )


@api_view(["POST"])
@permission_classes([AllowAny])
@throttle_classes([CredentialRateThrottle, AuthIpRateThrottle])
def login_view(request):
    """Authenticate and return an auth token."""
    username = (request.data.get("username") or "").strip()
    password = request.data.get("password") or ""

    if not username or not password:
        return Response(
            {"error": {"code": "missing_credentials", "message": "Username and password are required."}},
            status=status.HTTP_400_BAD_REQUEST,
        )

    from django.db.models import Q
    from django.utils import timezone
    from datetime import timedelta

    user = User.objects.filter(
        Q(username__iexact=username) | Q(email__iexact=username)
    ).first()

    if user is not None and user.locked_until:
        if user.locked_until <= timezone.now():
            from django.db import transaction

            with transaction.atomic():
                locked = User.objects.select_for_update().get(pk=user.pk)
                locked.failed_login_attempts = 0
                locked.locked_until = None
                locked.save(update_fields=["failed_login_attempts", "locked_until"])
            user.refresh_from_db()
        else:
            return Response(
                {
                    "error": {
                        "code": "account_locked",
                        "message": "Too many failed login attempts. Try again later.",
                    }
                },
                status=status.HTTP_423_LOCKED,
            )

    if user is None or not user.check_password(password):
        if user is not None:
            from django.db import transaction

            with transaction.atomic():
                locked = User.objects.select_for_update().get(pk=user.pk)
                locked.failed_login_attempts = (locked.failed_login_attempts or 0) + 1
                if locked.failed_login_attempts >= 5:
                    locked.locked_until = timezone.now() + timedelta(minutes=15)
                locked.save(update_fields=["failed_login_attempts", "locked_until"])
        return Response(
            {
                "error": {
                    "code": "invalid_credentials",
                    "message": "The username or password is incorrect.",
                }
            },
            status=status.HTTP_401_UNAUTHORIZED,
        )

    if not user.is_active:
        return Response(
            {
                "error": {
                    "code": "account_disabled",
                    "message": "This account has been disabled.",
                }
            },
            status=status.HTTP_403_FORBIDDEN,
        )

    from django.db import transaction

    with transaction.atomic():
        locked = User.objects.select_for_update().get(pk=user.pk)
        locked.failed_login_attempts = 0
        locked.locked_until = None
        locked.save(update_fields=["failed_login_attempts", "locked_until"])
    user.refresh_from_db()
    django_login(request, user)
    user.touch_activity()
    return Response({"user": UserSerializer(user).data, **_issue(request, user)})


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def logout_view(request):
    """End the session and revoke the API token that made the call.

    Only the token used for this request is revoked, so signing out on one
    device does not sign the user out everywhere else.
    """
    token = getattr(request, "auth", None)
    if isinstance(token, ApiToken):
        ApiToken.objects.filter(pk=token.pk).update(revoked_at=timezone.now())
    else:
        # The request came in over the session, not a token: there is no
        # single token to revoke, so all of them go.
        ApiToken.revoke_all(request.user)
    django_logout(request)
    return Response(status=status.HTTP_204_NO_CONTENT)


@api_view(["GET", "PATCH"])
@permission_classes([IsAuthenticated])
def profile_view(request):
    """Read or update the signed-in user's profile."""
    if request.method == "PATCH":
        serializer = ProfileUpdateSerializer(
            request.user, data=request.data, partial=True
        )
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(UserSerializer(request.user).data)

    return Response(UserSerializer(request.user).data)


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def change_password_view(request):
    """Change the signed-in user's password."""
    serializer = ChangePasswordSerializer(
        data=request.data, context={"request": request}
    )
    serializer.is_valid(raise_exception=True)
    serializer.save()
    # Every token is revoked after a password change, because a password
    # change is normally the answer to "someone else has my account".
    ApiToken.revoke_all(request.user)
    django_logout(request)
    return Response(
        {"message": "Your password has been changed. Please sign in again."},
        status=status.HTTP_200_OK,
    )


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def token_list_view(request):
    """List the live API sessions of the signed-in user.

    Only the prefix of each key is shown - the key itself is not stored
    and cannot be shown again.
    """
    tokens = ApiToken.objects.filter(user=request.user, revoked_at__isnull=True)
    return Response(
        {
            "tokens": [
                {
                    "prefix": token.prefix,
                    "created_at": token.created_at,
                    "expires_at": token.expires_at,
                    "last_used_at": token.last_used_at,
                    "user_agent": token.user_agent,
                    "ip_address": token.ip_address,
                    "current": getattr(request, "auth", None) == token,
                }
                for token in tokens
            ]
        }
    )


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def revoke_tokens_view(request):
    """Revoke every API session of the signed-in user."""
    revoked = ApiToken.revoke_all(request.user)
    return Response({"revoked": revoked})
