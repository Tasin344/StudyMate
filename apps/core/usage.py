"""AI cost accounting and daily quotas.

Every model call is made through :class:`apps.ai_engine.gemini_client.GeminiClient`,
which reports it with :func:`note_model_call`.  The call lands in the
innermost active :class:`UsageCollector` (a context variable, so concurrent
requests never mix), and :func:`record_ai_usage` writes the collected token
counts and cost onto one ``UsageEvent``.  Calls that no view claims are
recorded by ``AIUsageMiddleware`` at the end of the request, so nothing a
signed-in user triggers goes unaccounted.

Quotas are counted from ``UsageEvent`` rows for the current day in the site
``TIME_ZONE`` (or since an admin reset, whichever is later).
"""

from __future__ import annotations

import contextvars
import logging
import math
import threading
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Iterable

from django.conf import settings
from django.core.cache import cache
from django.core.mail import mail_admins
from django.db import IntegrityError, transaction
from django.db.models import Count, Q, Sum
from django.utils import timezone

logger = logging.getLogger("studymate.ai.usage")

#: Quota kinds accepted by :func:`enforce_quota`.
QUESTION = "question"
GENERATION = "generation"
#: Voice transcription (POST /api/ai/transcribe/): it has no daily count of
#: its own - only the daily cost cap applies - and is recorded as an
#: ``ai_call`` event with ``metadata.feature = "voice_transcription"``.
VOICE = "voice"

#: Event types that count as one tutor question.
QUESTION_EVENT_TYPE = "chat_question"
#: Event types that count as one generation.
GENERATION_EVENT_TYPES = (
    "summary",
    "quiz_generated",
    "flashcards_generated",
    "viva_generated",
    "glossary_generated",
    "answer_feedback",
)

_MICRO = Decimal("0.000001")
_MILLION = Decimal(1_000_000)
_ZERO = Decimal("0")

_ACTIVE: contextvars.ContextVar["UsageCollector | None"] = contextvars.ContextVar(
    "studymate_ai_usage_collector", default=None
)
_warned_models: set[str] = set()


# ---------------------------------------------------------------------------
# Pricing
# ---------------------------------------------------------------------------
def normalise_model(name: str | None) -> str:
    """Model names are priced without the API's ``models/`` prefix."""
    return (name or "").strip().removeprefix("models/")


def model_price(model: str) -> tuple[Decimal, Decimal]:
    """Return ``(input, output)`` USD per 1M tokens for ``model``."""
    prices = getattr(settings, "AI_MODEL_PRICES", {}) or {}
    key = normalise_model(model)
    pair = prices.get(key)
    if pair is None and key.endswith(":free"):
        # OpenRouter's free variants (``vendor/model:free``) cost nothing.
        return _ZERO, _ZERO
    if pair is None:
        if key and key not in _warned_models:
            _warned_models.add(key)
            logger.warning("No price configured for model %r; recording its cost as 0.", key)
        return _ZERO, _ZERO
    return Decimal(str(pair[0])), Decimal(str(pair[1]))


def compute_cost(model: str, tokens_in: int, tokens_out: int) -> Decimal:
    """Cost in USD of one call, rounded to a millionth of a dollar."""
    price_in, price_out = model_price(model)
    cost = (Decimal(int(tokens_in)) * price_in + Decimal(int(tokens_out)) * price_out) / _MILLION
    return cost.quantize(_MICRO, rounding=ROUND_HALF_UP)


def estimate_tokens(value: str | Iterable[str] | None) -> int:
    """Approximate token count (``AI_CHARS_PER_TOKEN`` characters per token)."""
    if not value:
        return 0
    if isinstance(value, str):
        chars = len(value)
    else:
        chars = sum(len(item or "") for item in value)
    per_token = max(1, int(getattr(settings, "AI_CHARS_PER_TOKEN", 4) or 4))
    return math.ceil(chars / per_token)


# ---------------------------------------------------------------------------
# Collecting model calls
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class ModelCall:
    """One call to a model."""

    operation: str
    model: str
    tokens_in: int
    tokens_out: int
    cost_usd: Decimal
    estimated: bool = False


@dataclass
class UsageCollector:
    """Accumulates the model calls made while it is active."""

    calls: list[ModelCall] = field(default_factory=list)
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False, compare=False)

    def add(self, call: ModelCall) -> None:
        with self._lock:
            self.calls.append(call)

    def claim(self) -> list[ModelCall]:
        """Return the collected calls and forget them, so they are recorded once."""
        with self._lock:
            calls, self.calls = self.calls, []
        return calls

    @contextmanager
    def activate(self):
        """Make this the collector that receives model calls.

        The previous collector is restored with ``set`` rather than
        ``ContextVar.reset``: a streaming response is iterated after the
        view returned, and a token from another context would not reset.
        """
        previous = _ACTIVE.get()
        _ACTIVE.set(self)
        try:
            yield self
        finally:
            _ACTIVE.set(previous)


@contextmanager
def track_ai_usage():
    """Collect the model calls made inside the ``with`` block."""
    collector = UsageCollector()
    with collector.activate():
        yield collector


def current_collector() -> UsageCollector | None:
    return _ACTIVE.get()


def note_model_call(
    operation: str,
    model: str,
    tokens_in: int,
    tokens_out: int,
    *,
    estimated: bool = False,
) -> ModelCall:
    """Report one model call.  Used by the Gemini client for every call."""
    name = normalise_model(model) or "unknown"
    tokens_in = max(0, int(tokens_in or 0))
    tokens_out = max(0, int(tokens_out or 0))
    call = ModelCall(
        operation=operation,
        model=name,
        tokens_in=tokens_in,
        tokens_out=tokens_out,
        cost_usd=compute_cost(name, tokens_in, tokens_out),
        estimated=estimated,
    )
    collector = _ACTIVE.get()
    if collector is None:
        logger.info(
            "AI call outside a usage context: %s %s in=%s out=%s cost=%s",
            operation, name, tokens_in, tokens_out, call.cost_usd,
        )
    else:
        collector.add(call)
    return call


def _summarise(calls: list[ModelCall]) -> tuple[str, dict]:
    """Pick the event's headline model and build the per-model breakdown."""
    by_model: dict[str, dict] = {}
    for call in calls:
        entry = by_model.setdefault(
            call.model, {"calls": 0, "tokens_in": 0, "tokens_out": 0, "cost_usd": _ZERO}
        )
        entry["calls"] += 1
        entry["tokens_in"] += call.tokens_in
        entry["tokens_out"] += call.tokens_out
        entry["cost_usd"] += call.cost_usd

    # The text model is the headline; embeddings only when nothing else ran.
    text_models = {c.model for c in calls if not c.operation.startswith("embed")}
    candidates = text_models or set(by_model)
    primary = max(
        candidates,
        key=lambda name: (by_model[name]["tokens_in"] + by_model[name]["tokens_out"], name),
        default="",
    )
    breakdown = {
        "calls": len(calls),
        "estimated": any(c.estimated for c in calls),
        "by_model": {
            name: {**entry, "cost_usd": str(entry["cost_usd"])} for name, entry in by_model.items()
        },
    }
    return primary, breakdown


def record_ai_usage(
    user,
    event_type: str,
    *,
    course=None,
    description: str = "",
    metadata: dict | None = None,
    collector: UsageCollector | None = None,
    calls: Iterable[ModelCall] | None = None,
):
    """Create a ``UsageEvent`` carrying the cost of the collected model calls.

    Args:
        user: the user the usage is billed to.
        event_type: a ``UsageEvent.EventType`` value.
        course: optional course the event belongs to.
        description: short human-readable description.
        metadata: extra JSON metadata for the event.
        collector: its calls are claimed and recorded on this event.
        calls: explicit calls to record (in addition to the collector's).

    Returns:
        The created ``UsageEvent``.
    """
    from .models import UsageEvent

    recorded = list(calls or [])
    if collector is not None:
        recorded.extend(collector.claim())

    meta = dict(metadata or {})
    primary = ""
    if recorded:
        primary, meta["ai_usage"] = _summarise(recorded)
    cost = sum((c.cost_usd for c in recorded), _ZERO)

    event = UsageEvent.objects.create(
        user=user,
        course=course,
        event_type=event_type,
        description=(description or "")[:255],
        metadata=meta,
        ai_model=primary[:64],
        tokens_in=sum(c.tokens_in for c in recorded),
        tokens_out=sum(c.tokens_out for c in recorded),
        cost_usd=cost,
    )
    if cost > 0:
        try:
            maybe_send_spend_alert()
        except Exception:  # noqa: BLE001 - an alert must never break the request
            logger.exception("AI spend alert check failed")
    return event


def record_unattributed_usage(user, calls: Iterable[ModelCall], *, description: str, course=None):
    """Bill model calls that no view recorded on an event of its own.

    Calls that cost something become one ``ai_call`` event, so they count
    towards the user's cost quota and the platform totals.  Free calls (the
    local fallback, free embedding models) are only logged: an activity row
    for every search query would flood the student's activity feed without
    changing any total that a limit depends on.

    Returns:
        The created ``UsageEvent``, or None when nothing was billed.
    """
    calls = list(calls)
    if not calls:
        return None
    if sum((c.cost_usd for c in calls), _ZERO) <= 0:
        logger.info(
            "Free AI usage on %s: %s",
            description,
            ", ".join(f"{c.operation} {c.model} in={c.tokens_in} out={c.tokens_out}" for c in calls),
        )
        return None
    from .models import UsageEvent

    return record_ai_usage(
        user, UsageEvent.EventType.AI_CALL, course=course, description=description, calls=calls
    )


# ---------------------------------------------------------------------------
# Aggregates
# ---------------------------------------------------------------------------
def day_window(now: datetime | None = None, tz=None) -> tuple[datetime, datetime]:
    """Start and end of the current day in ``tz`` (default: the site ``TIME_ZONE``)."""
    from .timezones import day_bounds

    tz = tz or timezone.get_default_timezone()
    return day_bounds(timezone.localtime(now or timezone.now(), tz).date(), tz)


def _ai_totals(queryset) -> dict:
    totals = queryset.aggregate(
        calls=Count("id", filter=~Q(ai_model="")),
        tokens_in=Sum("tokens_in"),
        tokens_out=Sum("tokens_out"),
        cost=Sum("cost_usd"),
    )
    return {
        "calls": totals["calls"] or 0,
        "tokens_in": totals["tokens_in"] or 0,
        "tokens_out": totals["tokens_out"] or 0,
        "cost_usd": totals["cost"] or _ZERO,
    }


def user_ai_usage(user, since: datetime | None = None) -> dict:
    """Model calls, tokens and cost recorded for ``user`` since ``since``."""
    from .models import UsageEvent

    queryset = UsageEvent.objects.filter(user=user)
    if since is not None:
        queryset = queryset.filter(created_at__gte=since)
    return _ai_totals(queryset)


def platform_ai_totals(since: datetime | None = None) -> dict:
    from .models import UsageEvent

    queryset = UsageEvent.objects.all()
    if since is not None:
        queryset = queryset.filter(created_at__gte=since)
    return _ai_totals(queryset)


def platform_ai_cost(since: datetime | None = None) -> Decimal:
    """Total model spend across all users since ``since``."""
    return platform_ai_totals(since)["cost_usd"]


# ---------------------------------------------------------------------------
# Quotas
# ---------------------------------------------------------------------------
class QuotaExceeded(Exception):
    """Raised before a model call that the user's daily quota does not allow."""

    def __init__(self, kind: str, limit, used, resets_at: datetime, tz=None):
        self.kind = kind
        self.limit = limit
        self.used = used
        self.resets_at = resets_at
        #: The user's zone; the reset time is shown on their clock.
        self.tz = tz or timezone.get_default_timezone()
        super().__init__(self.message)

    @property
    def message(self) -> str:
        when = timezone.localtime(self.resets_at, self.tz).strftime("%H:%M")
        zone = getattr(self.tz, "key", None) or str(self.tz)
        if self.kind == "questions":
            what = f"You've used all {self.limit} tutor questions for today."
        elif self.kind == "generations":
            what = f"You've used all {self.limit} AI generations for today."
        else:
            what = "You've reached today's AI usage allowance."
        return f"{what} Your quota resets at {when} ({zone})."

    @property
    def retry_after(self) -> int:
        return max(1, int((self.resets_at - timezone.now()).total_seconds()))

    def as_dict(self) -> dict:
        def _number(value):
            return float(value) if isinstance(value, Decimal) else value

        return {
            "error": {
                "code": "quota_exceeded",
                "message": self.message,
                "details": {
                    "kind": self.kind,
                    "limit": _number(self.limit),
                    "used": _number(self.used),
                    "resets_at": self.resets_at.isoformat(),
                },
            }
        }


@dataclass
class QuotaStatus:
    """A user's AI usage for today against their limits."""

    exempt: bool
    has_override: bool
    since: datetime
    resets_at: datetime
    questions_used: int
    questions_limit: int
    generations_used: int
    generations_limit: int
    cost_used: Decimal
    cost_limit: Decimal
    #: The user's zone, which decides when their day (and quota) starts.
    tz: object = None

    @property
    def zone_name(self) -> str:
        return getattr(self.tz, "key", None) or settings.TIME_ZONE

    def exceeded(self, kind: str) -> QuotaExceeded | None:
        """The quota that blocks a ``kind`` request, or None when it may run."""
        if self.exempt:
            return None
        if kind == QUESTION and self.questions_used >= self.questions_limit:
            return QuotaExceeded("questions", self.questions_limit, self.questions_used, self.resets_at, self.tz)
        if kind == GENERATION and self.generations_used >= self.generations_limit:
            return QuotaExceeded(
                "generations", self.generations_limit, self.generations_used, self.resets_at, self.tz
            )
        if self.cost_used >= self.cost_limit:
            return QuotaExceeded("cost", self.cost_limit, self.cost_used, self.resets_at, self.tz)
        return None

    def as_dict(self) -> dict:
        def _counter(used, limit):
            return {"used": used, "limit": limit, "remaining": max(0, limit - used)}

        return {
            "exempt": self.exempt,
            "has_override": self.has_override,
            "since": self.since.isoformat(),
            "resets_at": self.resets_at.isoformat(),
            "timezone": self.zone_name,
            "questions": _counter(self.questions_used, self.questions_limit),
            "generations": _counter(self.generations_used, self.generations_limit),
            "cost_usd": {
                "used": float(self.cost_used),
                "limit": float(self.cost_limit),
                "remaining": float(max(_ZERO, self.cost_limit - self.cost_used)),
            },
        }


def _is_exempt(user) -> bool:
    return bool(getattr(user, "is_staff", False) or getattr(user, "is_superuser", False))


def get_quota_status(user, now: datetime | None = None) -> QuotaStatus:
    """Today's usage and limits for ``user``."""
    from .models import AIQuotaOverride, UsageEvent

    from .timezones import user_timezone

    zone = user_timezone(user)
    start, end = day_window(now, zone)
    override = AIQuotaOverride.objects.filter(user=user).first()
    since = start
    if override is not None and override.reset_at and override.reset_at > since:
        since = override.reset_at

    totals = UsageEvent.objects.filter(user=user, created_at__gte=since).aggregate(
        questions=Count("id", filter=Q(event_type=QUESTION_EVENT_TYPE)),
        generations=Count("id", filter=Q(event_type__in=GENERATION_EVENT_TYPES)),
        cost=Sum("cost_usd"),
    )

    def _limit(name: str, default):
        value = getattr(override, name, None) if override is not None else None
        return default if value is None else value

    return QuotaStatus(
        exempt=_is_exempt(user),
        has_override=override is not None,
        since=since,
        resets_at=end,
        questions_used=totals["questions"] or 0,
        questions_limit=int(_limit("daily_question_limit", settings.AI_DAILY_QUESTION_LIMIT)),
        generations_used=totals["generations"] or 0,
        generations_limit=int(_limit("daily_generation_limit", settings.AI_DAILY_GENERATION_LIMIT)),
        cost_used=totals["cost"] or _ZERO,
        cost_limit=Decimal(str(_limit("daily_cost_limit_usd", settings.AI_DAILY_COST_LIMIT_USD))),
        tz=zone,
    )


def enforce_quota(user, kind: str) -> QuotaStatus:
    """Raise :class:`QuotaExceeded` when ``user`` may not make a ``kind`` request.

    Call this before the model is called.  Staff are exempt.
    """
    if kind not in (QUESTION, GENERATION, VOICE):
        raise ValueError(f"Unknown quota kind: {kind!r}")
    status = get_quota_status(user)
    exceeded = status.exceeded(kind)
    if exceeded is not None:
        raise exceeded
    return status


def reset_quota(user, *, by=None, reason: str = ""):
    """Restart today's count for ``user``; usage so far no longer counts."""
    from .models import AIQuotaOverride

    override, _ = AIQuotaOverride.objects.get_or_create(user=user)
    override.reset_at = timezone.now()
    if by is not None and getattr(by, "is_authenticated", False):
        override.updated_by = by
    if reason:
        override.reason = reason[:255]
    override.save()
    return override


# ---------------------------------------------------------------------------
# Platform spend alert
# ---------------------------------------------------------------------------
def maybe_send_spend_alert(now: datetime | None = None) -> bool:
    """Email ``settings.ADMINS`` the first time today's spend reaches the budget.

    A cache flag skips the check once today's alert went out; the unique
    ``AISpendAlert.date`` row guarantees a single email per day across
    processes and cache flushes.

    Returns:
        True when this call sent the alert.
    """
    from .models import AISpendAlert, UsageEvent

    budget = Decimal(str(getattr(settings, "AI_DAILY_PLATFORM_BUDGET_USD", 0) or 0))
    if budget <= 0:
        return False
    start, _end = day_window(now)
    day = start.date()
    flag_key = f"ai:spend-alert:{day.isoformat()}"
    if cache.get(flag_key):
        return False

    total = platform_ai_cost(start)
    if total < budget:
        return False

    recipients = len(getattr(settings, "ADMINS", []) or [])
    try:
        with transaction.atomic():
            _alert, created = AISpendAlert.objects.get_or_create(
                date=day,
                defaults={"cost_usd": total, "budget_usd": budget, "recipients": recipients},
            )
    except IntegrityError:
        created = False
    cache.set(flag_key, True, 26 * 3600)
    if not created:
        return False

    top = (
        UsageEvent.objects.filter(created_at__gte=start, cost_usd__gt=0)
        .values("user__username")
        .annotate(cost=Sum("cost_usd"))
        .order_by("-cost")[:5]
    )
    lines = [
        f"Today's AI spend is ${total:.4f}, which reached the daily budget of ${budget:.2f} "
        f"(AI_DAILY_PLATFORM_BUDGET_USD).",
        "",
        "Top users today:",
        *[f"  {row['user__username']}: ${row['cost']:.4f}" for row in top],
        "",
        "Run `manage.py ai_cost_report` for the full breakdown.",
    ]
    logger.warning("AI spend %s reached the daily budget %s", total, budget)
    try:
        mail_admins(
            f"AI spend reached the daily budget (${total:.2f} of ${budget:.2f})",
            "\n".join(lines),
            fail_silently=False,
        )
    except Exception:  # noqa: BLE001 - the alert is logged above either way
        logger.exception("Could not email the AI spend alert")
    return True
