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

from apps.accounts.lifecycle import complete_password_reset, request_password_reset
from apps.accounts.serializers import (
    AccountRegistrationSerializer,
    AccountUserSerializer,
    PasswordResetConfirmSerializer,
    PasswordResetLinkSerializer,
    PasswordResetRequestSerializer,
    VerifyEmailSerializer,
)
from apps.accounts.services import (
    is_email_verified,
    record_email_verification,
    send_verification_email,
    verify_email_token,
)
from apps.accounts.throttling import (
    PasswordResetAccountThrottle,
    PasswordResetIpThrottle,
    VerifyEmailResendThrottle,
)

from .models import ApiToken
from .serializers import ChangePasswordSerializer, ProfileUpdateSerializer
from .throttling import AuthIpRateThrottle, CredentialRateThrottle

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


#: How fields are named in messages that the sign-up form shows as-is.
_FIELD_LABELS = {
    "username": "Username",
    "email": "Email",
    "full_name": "Full name",
    "institution": "Institution",
    "password": "Password",
    "password_confirm": "Confirm password",
}


def _validation_failed(errors) -> Response:
    """The standard error envelope, with the first problem as the message.

    The app's sign-up form shows only ``error.message``, so the message names
    the field and the problem instead of a generic sentence.  The field
    errors are also copied to the top level, like the exception handler does.
    """
    first_field, problems = next(iter(errors.items()))
    problem = str(problems[0] if isinstance(problems, (list, tuple)) and problems else problems)
    label = _FIELD_LABELS.get(first_field)
    body = {
        "error": {
            "code": "invalid",
            "message": f"{label}: {problem}" if label else problem,
            "details": errors,
        }
    }
    for key, value in errors.items():
        body.setdefault(key, [str(v) for v in value] if isinstance(value, (list, tuple)) else value)
    return Response(body, status=status.HTTP_400_BAD_REQUEST)


@api_view(["POST"])
@permission_classes([AllowAny])
@throttle_classes([CredentialRateThrottle, AuthIpRateThrottle])
def register_view(request):
    """Create a student account and return an auth token.

    The Terms of Service and the Privacy Policy have to be accepted
    (``accept_terms: true``); the moment is stored on the account.
    """
    serializer = AccountRegistrationSerializer(data=request.data)
    if not serializer.is_valid():
        return _validation_failed(serializer.errors)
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
    try:
        send_verification_email(user, request)
    except Exception:  # noqa: BLE001
        import logging

        logging.getLogger("studymate.accounts").exception(
            "Could not send the verification email to %s", user.email
        )

    return Response(
        {
            "user": AccountUserSerializer(user).data,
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
    return Response({"user": AccountUserSerializer(user).data, **_issue(request, user)})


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
    return Response(AccountUserSerializer(request.user).data)


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def avatar_view(request, user_id):
    """A profile picture, for its owner (and staff) only.

    Uploads live in the private upload root, which is never served directly.
    """
    import mimetypes

    from django.http import FileResponse, Http404

    if str(request.user.pk) != str(user_id) and not request.user.is_staff:
        raise Http404
    owner = get_user_model().objects.filter(pk=user_id).only("avatar").first()
    if owner is None or not owner.avatar:
        raise Http404
    try:
        handle = owner.avatar.open("rb")
    except (FileNotFoundError, OSError) as exc:
        raise Http404 from exc
    content_type = mimetypes.guess_type(owner.avatar.name)[0] or "application/octet-stream"
    response = FileResponse(handle, content_type=content_type)
    response["Cache-Control"] = "private, max-age=86400"
    response["X-Content-Type-Options"] = "nosniff"
    return response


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


# -- password reset ---------------------------------------------------------
#: The one answer to a reset request, whether or not the account exists.
PASSWORD_RESET_SENT = (
    "If an account matches what you entered, a link to choose a new password "
    "is on its way. Check your inbox and spam folder."
)


@api_view(["POST"])
@permission_classes([AllowAny])
@throttle_classes([PasswordResetIpThrottle, PasswordResetAccountThrottle])
def password_reset_view(request):
    """Mail a password-reset link to a username or an email address.

    The answer is identical whether or not the account exists, so the
    endpoint cannot be used to find out who studies here.  It is limited
    per client address and per account name.
    """
    serializer = PasswordResetRequestSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    request_password_reset(serializer.validated_data["email"], request)
    return Response({"message": PASSWORD_RESET_SENT}, status=status.HTTP_200_OK)


@api_view(["POST"])
@permission_classes([AllowAny])
@throttle_classes([AuthIpRateThrottle])
def password_reset_validate_view(request):
    """Tell the app whether a reset link still works, before a password is typed."""
    serializer = PasswordResetLinkSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    return Response({"valid": True, "username": serializer.validated_data["user"].get_username()})


@api_view(["POST"])
@permission_classes([AllowAny])
@throttle_classes([AuthIpRateThrottle])
def password_reset_confirm_view(request):
    """Choose a new password with the uid and token out of a reset link.

    The project's password validators apply.  Afterwards every API token
    and every browser session of the account has stopped working.
    """
    serializer = PasswordResetConfirmSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    complete_password_reset(
        serializer.validated_data["user"], serializer.validated_data["new_password"]
    )
    return Response(
        {"message": "Your password has been changed. Sign in with the new one."},
        status=status.HTTP_200_OK,
    )


# -- email verification ------------------------------------------------------
@api_view(["POST"])
@permission_classes([AllowAny])
@throttle_classes([AuthIpRateThrottle])
def verify_email_view(request):
    """Verify an email address with the token out of the verification mail."""
    serializer = VerifyEmailSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    user = verify_email_token(serializer.validated_data["token"])
    if user is None:
        return Response(
            {
                "error": {
                    "code": "invalid_token",
                    "message": "This verification link is invalid or has expired.",
                }
            },
            status=status.HTTP_400_BAD_REQUEST,
        )
    newly_verified = record_email_verification(user)
    return Response({"verified": True, "already_verified": not newly_verified})


@api_view(["POST"])
@permission_classes([IsAuthenticated])
@throttle_classes([VerifyEmailResendThrottle])
def resend_verification_view(request):
    """Send the signed-in user another verification mail."""
    if is_email_verified(request.user):
        return Response({"sent": False, "already_verified": True})
    sent = send_verification_email(request.user, request)
    if not sent:
        return Response(
            {
                "error": {
                    "code": "mail_failed",
                    "message": "The email could not be sent right now. Try again later.",
                }
            },
            status=status.HTTP_503_SERVICE_UNAVAILABLE,
        )
    return Response({"sent": True, "email": request.user.email})
