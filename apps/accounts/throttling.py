"""Rate limits of the account endpoints.

The rates live in ``REST_FRAMEWORK["DEFAULT_THROTTLE_RATES"]`` (see
``studymate/settings_parts/accounts.py``) so a deployment can tune them.
"""

from __future__ import annotations

import hashlib

from rest_framework.throttling import SimpleRateThrottle, UserRateThrottle

from apps.api.throttling import _client_address


class PasswordResetIpThrottle(SimpleRateThrottle):
    """Reset requests per client address, whatever account they name."""

    scope = "password_reset_ip"

    def get_cache_key(self, request, view):
        return self.cache_format % {"scope": self.scope, "ident": _client_address(request)}


class PasswordResetAccountThrottle(SimpleRateThrottle):
    """Reset requests per account name, from whichever address.

    The bucket is keyed on what was typed - not on whether an account
    exists - so a throttled answer gives nothing away.  The value is
    hashed so addresses are not stored in the cache in clear text.
    """

    scope = "password_reset_account"

    def get_cache_key(self, request, view):
        try:
            value = request.data.get("email") if isinstance(request.data, dict) else None
        except Exception:  # noqa: BLE001 - a malformed body must not 500
            value = None
        if not isinstance(value, str) or not value.strip():
            return None
        digest = hashlib.sha256(value.strip().lower().encode("utf-8")).hexdigest()
        return self.cache_format % {"scope": self.scope, "ident": digest}


class VerifyEmailResendThrottle(UserRateThrottle):
    """How often a signed-in user may ask for another verification mail."""

    scope = "verify_email_resend"


class AccountExportThrottle(UserRateThrottle):
    """Data exports per user (they read every file the user owns)."""

    scope = "account_export"


class AccountDeleteThrottle(UserRateThrottle):
    """Deletion attempts per user; they check the password, so they are capped."""

    scope = "account_delete"


class SampleCourseThrottle(UserRateThrottle):
    """Sample-course requests per user."""

    scope = "account_sample"
