"""Token authentication for the API.

Django's ``rest_framework.authtoken`` keeps the key in the database in the
clear and never expires it.  This module authenticates against
:mod:`apps.api.models` instead: the key is hashed on the way in, the token
carries an expiry date, and a single session can be revoked without
disturbing the others.
"""

from __future__ import annotations

from django.utils import timezone
from rest_framework import exceptions
from rest_framework.authentication import BaseAuthentication, get_authorization_header

from .models import ApiToken

#: How stale the "last used" stamp may get before it is written again.  A
#: write on every single request would mean a database update per API
#: call, and the stamp is only advisory, so it is written at most once a
#: minute per token.
LAST_USED_WRITE_INTERVAL_SECONDS = 60


class ExpiringTokenAuthentication(BaseAuthentication):
    """``Authorization: Token <key>``.

    The key is looked up by its hash.  A key that is unknown, expired or
    revoked produces the same error, so a caller cannot probe for which
    tokens exist.
    """

    keyword = "Token"

    def authenticate(self, request):
        header = get_authorization_header(request).split()
        if not header:
            return None

        if header[0].lower() != self.keyword.lower().encode():
            # Not our scheme - let another authenticator have a go.
            return None

        if len(header) == 1:
            raise exceptions.AuthenticationFailed("Invalid token header. No credentials provided.")
        if len(header) > 2:
            raise exceptions.AuthenticationFailed(
                "Invalid token header. Token string should not contain spaces."
            )

        try:
            key = header[1].decode()
        except UnicodeError:
            raise exceptions.AuthenticationFailed(
                "Invalid token header. Token string should not contain invalid characters."
            )

        token = ApiToken.resolve(key)
        if token is None:
            raise exceptions.AuthenticationFailed("Invalid or expired token.")

        if not token.user.is_active:
            raise exceptions.AuthenticationFailed("Invalid or expired token.")

        self._stamp_last_used(token)

        return (token.user, token)

    def authenticate_header(self, request):
        # Tells a client that it may send the header again; without this
        # DRF answers 403 instead of 401.
        return self.keyword

    @staticmethod
    def _stamp_last_used(token: ApiToken) -> None:
        now = timezone.now()
        if token.last_used_at is None or (
            now - token.last_used_at
        ).total_seconds() >= LAST_USED_WRITE_INTERVAL_SECONDS:
            ApiToken.objects.filter(pk=token.pk).update(last_used_at=now)
            token.last_used_at = now
