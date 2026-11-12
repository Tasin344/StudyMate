"""Serializers of the account lifecycle API (registration terms, password
reset, email verification, account deletion)."""

from __future__ import annotations

from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.contrib.auth.tokens import default_token_generator
from django.core.exceptions import ValidationError as DjangoValidationError
from django.utils import timezone
from django.utils.encoding import force_str
from django.utils.http import urlsafe_base64_decode
from rest_framework import serializers

from apps.api.serializers import RegistrationSerializer, UserSerializer

from .services import is_email_verified

User = get_user_model()

#: What a student has to type to confirm that their account should go.
DELETE_CONFIRMATION = "DELETE"

TERMS_REQUIRED = "Accept the Terms of Service and the Privacy Policy to create an account."
INVALID_RESET_LINK = "This reset link is invalid or has expired. Request a new one."


class AccountUserSerializer(UserSerializer):
    """The signed-in user, plus the account-lifecycle state the app needs."""

    email_verified = serializers.SerializerMethodField()

    class Meta(UserSerializer.Meta):
        fields = tuple(UserSerializer.Meta.fields) + (
            "email_verified",
            "terms_accepted_at",
            "onboarding_dismissed_at",
        )
        read_only_fields = tuple(UserSerializer.Meta.read_only_fields) + (
            "terms_accepted_at",
            "onboarding_dismissed_at",
        )

    def get_email_verified(self, obj) -> bool:
        return is_email_verified(obj)


class AccountRegistrationSerializer(RegistrationSerializer):
    """Registration that records the acceptance of the terms.

    The check runs in ``validate`` next to the password-match check, so a
    form with several problems reports all of them at once.
    """

    accept_terms = serializers.BooleanField(write_only=True, required=False, default=False)

    class Meta(RegistrationSerializer.Meta):
        fields = tuple(RegistrationSerializer.Meta.fields) + ("accept_terms",)

    def validate(self, attrs):
        errors = {}
        if attrs.get("password") != attrs.get("password_confirm"):
            errors["password_confirm"] = ["The two password fields do not match."]
        if attrs.get("accept_terms") is not True:
            errors["accept_terms"] = [TERMS_REQUIRED]
        if errors:
            raise serializers.ValidationError(errors)
        return attrs

    def create(self, validated_data):
        validated_data.pop("accept_terms", None)
        validated_data["terms_accepted_at"] = timezone.now()
        return super().create(validated_data)


class PasswordResetRequestSerializer(serializers.Serializer):
    """A username or an email address, like the sign-in accepts."""

    email = serializers.CharField(max_length=254, trim_whitespace=True)


class PasswordResetLinkSerializer(serializers.Serializer):
    """The two halves of a reset link; resolves to the account it is for."""

    uid = serializers.CharField(max_length=64)
    token = serializers.CharField(max_length=128)

    def validate(self, attrs):
        try:
            pk = force_str(urlsafe_base64_decode(attrs["uid"]))
            user = User._default_manager.get(pk=pk)
        except (TypeError, ValueError, OverflowError, User.DoesNotExist, DjangoValidationError):
            user = None
        if (
            user is None
            or not user.is_active
            or not default_token_generator.check_token(user, attrs["token"])
        ):
            raise serializers.ValidationError({"token": [INVALID_RESET_LINK]}, code="invalid_link")
        attrs["user"] = user
        return attrs


class PasswordResetConfirmSerializer(PasswordResetLinkSerializer):
    """A valid reset link plus the new password, checked by the validators."""

    new_password = serializers.CharField(write_only=True, max_length=128, trim_whitespace=False)
    new_password_confirm = serializers.CharField(
        write_only=True, max_length=128, trim_whitespace=False
    )

    def validate(self, attrs):
        attrs = super().validate(attrs)
        if attrs["new_password"] != attrs["new_password_confirm"]:
            raise serializers.ValidationError(
                {"new_password_confirm": ["The two password fields do not match."]}
            )
        try:
            validate_password(attrs["new_password"], attrs["user"])
        except DjangoValidationError as exc:
            raise serializers.ValidationError({"new_password": list(exc.messages)}) from exc
        return attrs


class VerifyEmailSerializer(serializers.Serializer):
    token = serializers.CharField(max_length=256)


class DeleteAccountSerializer(serializers.Serializer):
    """The current password and the typed confirmation word."""

    password = serializers.CharField(write_only=True, max_length=128, trim_whitespace=False)
    confirm = serializers.CharField(max_length=32)

    def validate_password(self, value):
        if not self.context["request"].user.check_password(value):
            raise serializers.ValidationError("Your password is incorrect.")
        return value

    def validate_confirm(self, value):
        if value.strip() != DELETE_CONFIRMATION:
            raise serializers.ValidationError(f"Type {DELETE_CONFIRMATION} to confirm.")
        return value


class OnboardingUpdateSerializer(serializers.Serializer):
    dismissed = serializers.BooleanField()
