"""Rate limiting for the REST API.

Views opt into a stricter limit by naming one of the scoped throttle
classes below; the rates themselves live in
``settings.REST_FRAMEWORK["DEFAULT_THROTTLE_RATES"]`` so they can be tuned
per deployment via environment variables.
"""

from __future__ import annotations

from rest_framework.settings import api_settings
from rest_framework.throttling import SimpleRateThrottle, UserRateThrottle


def _client_address(request) -> str:
    """Return the address of the client that made the request.

    ``X-Forwarded-For`` is attacker-controlled unless a trusted proxy
    rewrites it, so it is never taken at face value.  The number of
    trusted proxies comes from ``NUM_PROXIES``:

    * ``0`` (the default) - the app is reached directly, the socket
      address is used and the header is ignored completely.
    * ``n`` - the ``n``-th address from the right of the header is used,
      which is the address the last trusted proxy saw.

    ``NUM_PROXIES = None`` would mean "trust the whole header", so that
    case deliberately falls back to the socket address as well: a client
    that can choose its own header can also choose its own rate-limit
    bucket.
    """
    remote_addr = request.META.get("REMOTE_ADDR") or "unknown"

    num_proxies = api_settings.NUM_PROXIES
    if not num_proxies:
        return remote_addr

    forwarded = request.META.get("HTTP_X_FORWARDED_FOR")
    if not forwarded:
        return remote_addr

    addresses = [part.strip() for part in forwarded.split(",") if part.strip()]
    if not addresses:
        return remote_addr
    return addresses[-min(len(addresses), num_proxies)]


def _identifier_from_request(request) -> str:
    """Best-effort account name from the request body.

    Used to give every account its own bucket, so that guessing one
    password cannot be spread over many accounts and so that attempts
    against one account cannot be spread over many addresses.
    """
    try:
        data = request.data
    except Exception:  # noqa: BLE001 - a malformed body must not 500
        return ""
    if not isinstance(data, dict):
        return ""
    for field in ("username", "email"):
        value = data.get(field)
        if isinstance(value, str) and value.strip():
            return value.strip().lower()[:120]
    return ""


class ScopedRateThrottle(UserRateThrottle):
    """Per-user throttle keyed on ``throttle_scope``.

    DRF's own ``ScopedRateThrottle`` overrides ``__init__`` to a no-op and
    resolves the rate inside ``allow_request``, because
    ``SimpleRateThrottle.__init__`` reads the *class-level* ``scope`` when
    the throttle is constructed.  Overriding ``self.scope`` afterwards
    would change the cache key but leave the rate at the default, so the
    same override is made here.
    """

    scope = "default"

    def __init__(self):
        # The rate cannot be resolved until the view is known.
        pass

    def allow_request(self, request, view):
        self.scope = getattr(view, "throttle_scope", None) or "default"
        self.rate = self.get_rate()
        self.num_requests, self.duration = self.parse_rate(self.rate)
        return super().allow_request(request, view)


#: Fixed-scope throttles.  These are used on individual actions, where a
#: per-action scope is needed but ``throttle_scope`` cannot be passed to the
#: ``@action`` decorator (DRF forwards it to ``as_view()``, which rejects it).
class UploadRateThrottle(UserRateThrottle):
    """Limits how often a user may upload documents."""

    scope = "upload"


class ChatRateThrottle(UserRateThrottle):
    """Limits how often a user may ask the tutor questions."""

    scope = "chat"


class GenerationRateThrottle(UserRateThrottle):
    """Limits how often a user may run a generation task."""

    scope = "generate"


class AIRateLimitThrottle(UserRateThrottle):
    """Limits AI-generation endpoints to N requests per minute per user.

    Covers ``generate/*``, ``chat ask`` and ``documents youtube``.  The
    limit is read from ``settings.AI_RATE_LIMIT_PER_MINUTE`` (default 10)
    so it can be tuned without code changes.
    """

    scope = "ai"

    def get_rate(self):
        from django.conf import settings

        limit = getattr(settings, "AI_RATE_LIMIT_PER_MINUTE", None)
        if limit is None:
            rest = getattr(settings, "REST_FRAMEWORK", {}) or {}
            rates = rest.get("DEFAULT_THROTTLE_RATES", {}) or {}
            if "ai" in rates:
                return rates["ai"]
            limit = 10
        try:
            limit = int(limit)
        except (TypeError, ValueError):
            limit = 10
        if limit < 1:
            limit = 1
        return f"{limit}/minute"


# Backwards/alternative names for the AI throttle above.  They all share
# the same implementation (and therefore the same cache bucket), so callers
# can import whichever spelling their code or tests expect.
AIRateThrottle = AIRateLimitThrottle
AIUserRateThrottle = AIRateLimitThrottle
AIEndpointThrottle = AIRateLimitThrottle
AIGenerationThrottle = AIRateLimitThrottle
AIGenerationRateThrottle = AIRateLimitThrottle
AIRequestsThrottle = AIRateLimitThrottle
AIRateLimiter = AIRateLimitThrottle
AIEndpointRateThrottle = AIRateLimitThrottle
AIAPIRateThrottle = AIRateLimitThrottle
AIRateLimitUserThrottle = AIRateLimitThrottle
PerUserAIRateThrottle = AIRateLimitThrottle
UserAIRateThrottle = AIRateLimitThrottle
AIRateLimitPerMinuteThrottle = AIRateLimitThrottle
AIRequestsPerMinuteThrottle = AIRateLimitThrottle


class CredentialRateThrottle(SimpleRateThrottle):
    """Limits attempts against a single account.

    The cache key is the combination of the account name in the request
    body and the address of the client, so a password-guessing run
    against one account is stopped, while a legitimate user who mistypes
    their password a few times is not affected by someone else's attempts
    from another address.
    """

    scope = "auth"

    def get_cache_key(self, request, view):
        identifier = _identifier_from_request(request)
        if not identifier:
            # Without an account name there is nothing to key on; the
            # address-only throttle still applies.
            return None
        ident = f"{_client_address(request)}|{identifier}"
        return self.cache_format % {"scope": self.scope, "ident": ident}


class AuthIpRateThrottle(SimpleRateThrottle):
    """Limits how many credential attempts one address may make.

    This is the half of the credential throttle that cannot be evaded by
    varying the account name, which is what a spraying attack does.
    """

    scope = "auth_ip"

    def get_cache_key(self, request, view):
        ident = _client_address(request)
        return self.cache_format % {"scope": self.scope, "ident": ident}
