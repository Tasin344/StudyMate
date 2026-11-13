"""The API token model.

A token is a bearer credential: whoever holds it *is* the account.  Django's
own token model keeps the key in the database in the clear, gives it no
expiry date and offers no way to revoke one token without deleting the row,
so a leaked key stays valid for as long as the account exists.

This model stores a hash of the key, gives the token an expiry date and
keeps a revocation flag, so a leak can be closed and its damage is bounded
in time.  The plaintext key is returned exactly once, when the token is
issued, and cannot be recovered afterwards.
"""

from __future__ import annotations

import hashlib
import secrets
import uuid
from datetime import timedelta

from django.conf import settings
from django.db import models
from django.utils import timezone

#: How many bytes of randomness a token carries.  32 bytes is 256 bits,
#: which cannot be guessed.
TOKEN_BYTES = 32

#: How many characters of the key are kept in the clear, so that a user can
#: recognise a token in a list of their sessions.
PREFIX_LENGTH = 8


def hash_token(raw: str) -> str:
    """The hash of a token key.

    A plain SHA-256 is enough here and is deliberately not a password hash:
    the key is 256 bits of random data, so there is nothing to brute-force
    and the lookup has to be a single indexed query.
    """
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


class ApiToken(models.Model):
    """One API session."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="api_tokens",
    )
    #: The hash of the key.  The key itself is never stored.
    key_hash = models.CharField(max_length=64, unique=True, db_index=True)
    #: The first few characters of the key, so a user can tell their
    #: sessions apart without the key ever being recoverable.
    prefix = models.CharField(max_length=16, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField(null=True, blank=True)
    last_used_at = models.DateTimeField(null=True, blank=True)
    revoked_at = models.DateTimeField(null=True, blank=True)
    user_agent = models.CharField(max_length=300, blank=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)

    class Meta:
        ordering = ("-created_at",)
        indexes = [
            models.Index(fields=["user", "-created_at"]),
        ]
        verbose_name = "API token"
        verbose_name_plural = "API tokens"

    def __str__(self) -> str:
        return f"{self.user} · {self.prefix}…"

    # -- state ----------------------------------------------------------
    @property
    def is_active(self) -> bool:
        """Is this token still usable?"""
        if self.revoked_at is not None:
            return False
        if self.expires_at is not None and self.expires_at <= timezone.now():
            return False
        return True

    @property
    def is_expired(self) -> bool:
        return self.expires_at is not None and self.expires_at <= timezone.now()

    @property
    def is_revoked(self) -> bool:
        return self.revoked_at is not None

    # -- issuing --------------------------------------------------------
    @classmethod
    def issue(
        cls,
        user,
        *,
        user_agent: str = "",
        ip_address: str | None = None,
    ) -> tuple[ApiToken, str]:
        """Create a token for an account.

        Returns:
            The token and its key.  The key is the only time the plaintext
            is available; afterwards only its hash is stored.
        """
        raw = secrets.token_urlsafe(TOKEN_BYTES)
        ttl_days = getattr(settings, "API_TOKEN_TTL_DAYS", 30)
        expires_at = (
            timezone.now() + timedelta(days=ttl_days) if ttl_days else None
        )
        from django.db import transaction

        with transaction.atomic():
            # Serialise the issuances of one account so two concurrent
            # sign-ins cannot both pass the limit check before either revoke.
            cls._lock_account(user)
            token = cls.objects.create(
                user=user,
                key_hash=hash_token(raw),
                prefix=raw[:PREFIX_LENGTH],
                expires_at=expires_at,
                user_agent=(user_agent or "")[:300],
                ip_address=ip_address,
            )
            cls.enforce_limit(user)
        return token, raw

    @classmethod
    def resolve(cls, raw: str) -> ApiToken | None:
        """Find the active token for a key.

        Returns ``None`` for a key that is unknown, revoked or expired - the
        three cases are deliberately indistinguishable to the caller, so
        that a probe cannot tell them apart.
        """
        if not raw:
            return None
        token = cls.objects.filter(key_hash=hash_token(raw)).first()
        if token is None or not token.is_active:
            return None
        return token

    @classmethod
    def revoke_all(cls, user) -> int:
        """Revoke every token of an account.

        Used when the password changes and when the user signs out of every
        session.
        """
        return cls.objects.filter(user=user, revoked_at__isnull=True).update(
            revoked_at=timezone.now()
        )

    @staticmethod
    def _lock_account(user) -> None:
        """Row-lock the account (inside a transaction) for token bookkeeping.

        A primary-key lock, never a range lock on the token table: InnoDB's
        locking scans of the ``(user, created_at)`` index also lock the
        neighbouring entries of *other* accounts, so two accounts signing in
        at the same moment deadlocked (MySQL error 1213, a 500 on sign-in).
        """
        type(user)._default_manager.select_for_update().filter(pk=user.pk).values_list("pk", flat=True).first()

    @classmethod
    def enforce_limit(cls, user) -> int:
        """Keep the number of live sessions of an account within the limit.

        The oldest sessions are revoked first.  A token that has already
        expired does not count as a session.  Returns how many were
        revoked.
        """
        from django.db import transaction

        limit = getattr(settings, "API_MAX_ACTIVE_TOKENS", 0)
        if not limit:
            return 0
        now = timezone.now()
        with transaction.atomic():
            cls._lock_account(user)
            live = list(
                cls.objects.filter(user=user, revoked_at__isnull=True)
                .filter(models.Q(expires_at__isnull=True) | models.Q(expires_at__gt=now))
                .order_by("-created_at")
            )
            surplus = live[limit:]
            if not surplus:
                return 0
            return cls.objects.filter(pk__in=[token.pk for token in surplus]).update(
                revoked_at=now
            )
