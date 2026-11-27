"""Staff console API (``/api/staff/``).

Read the whole platform and make the few changes staff are allowed to
make.  Every endpoint requires ``is_staff`` (``IsAdminUser``); every change
writes a ``StaffAuditLog`` entry in the same transaction.  There is no
impersonation and nothing here ever reads or returns credential data.

Lists are computed with annotations and correlated subqueries so that the
number of queries does not grow with the number of rows.
"""

from __future__ import annotations

import dataclasses
import importlib
import logging
from datetime import datetime, time, timedelta
from decimal import Decimal

from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import transaction
from django.db.models import (
    Avg,
    Count,
    DecimalField,
    Exists,
    F,
    IntegerField,
    OuterRef,
    Q,
    Subquery,
    Sum,
    Value,
)
from django.db.models.functions import Coalesce, TruncDate
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import generics, serializers, status
from rest_framework.exceptions import APIException, PermissionDenied, ValidationError
from rest_framework.permissions import IsAdminUser
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.services import (
    EMAIL_VERIFIED_EVENT,
    is_email_verified,
    send_verification_email,
)
from apps.api.models import ApiToken
from apps.chat.models import Message
from apps.core.models import UsageEvent
from apps.courses.models import Course
from apps.dashboard import admin_console
from apps.documents.models import Document
from apps.documents.queue import enqueue_processing
from apps.quizzes.models import Quiz
from apps.support.models import StaffAuditLog, SupportTicket
from apps.support.serializers import (
    StaffAuditLogSerializer,
    StaffTicketSerializer,
    StaffTicketUpdateSerializer,
)
from apps.support.services import notify_reply_in_app, record_staff_action, send_reply_email

from .serializers_staff import (
    StaffDocumentSerializer,
    StaffUserDetailSerializer,
    StaffUserRowSerializer,
)

logger = logging.getLogger(__name__)
User = get_user_model()

#: An event that called an AI model.
AI_CALL = ~Q(ai_model="") | Q(tokens_in__gt=0) | Q(tokens_out__gt=0)
TOKENS = F("tokens_in") + F("tokens_out")
MONEY = DecimalField(max_digits=14, decimal_places=6)
MAX_USAGE_DAYS = 90


def quota_api():
    """``(get_quota_status, reset_quota)`` when the quota module exists, else None."""
    try:
        module = importlib.import_module("apps.core.usage")
    except ImportError:
        return None
    get_status = getattr(module, "get_quota_status", None)
    reset = getattr(module, "reset_quota", None)
    if callable(get_status) and callable(reset):
        return get_status, reset
    return None


def _money(value) -> float:
    return round(float(value or 0), 6)


def _local_midnight(day):
    return timezone.make_aware(datetime.combine(day, time.min))


def _stuck_cutoff():
    minutes = getattr(settings, "STAFF_STUCK_DOCUMENT_MINUTES", 15)
    return timezone.now() - timedelta(minutes=minutes)


def _stuck_q():
    return Q(
        status__in=[Document.Status.PENDING, Document.Status.PROCESSING],
        updated_at__lt=_stuck_cutoff(),
    )


def _count_of(queryset, fk: str):
    """Correlated ``COUNT(*)`` of ``queryset`` (already filtered on ``fk``)."""
    return Coalesce(
        Subquery(
            queryset.order_by().values(fk).annotate(n=Count("pk")).values("n")[:1],
            output_field=IntegerField(),
        ),
        Value(0),
    )


def annotated_users():
    """Users with the per-row numbers of the staff list, in one query."""
    since = timezone.now() - timedelta(days=30)
    events = UsageEvent.objects.filter(user=OuterRef("pk"))
    recent_ai = events.filter(created_at__gte=since).filter(AI_CALL)
    return User.objects.annotate(
        course_count=_count_of(Course.objects.filter(owner=OuterRef("pk")), "owner"),
        document_count=_count_of(Document.objects.filter(owner=OuterRef("pk")), "owner"),
        ai_calls_30d=_count_of(recent_ai, "user"),
        cost_30d=Coalesce(
            Subquery(
                events.filter(created_at__gte=since).order_by().values("user")
                .annotate(s=Sum("cost_usd")).values("s")[:1],
                output_field=MONEY,
            ),
            Value(Decimal("0")),
            output_field=MONEY,
        ),
        last_event_at=Subquery(events.order_by("-created_at").values("created_at")[:1]),
        email_verified=Exists(events.filter(event_type=EMAIL_VERIFIED_EVENT)),
    )


class StaffOnly:
    """Common configuration of every staff endpoint."""

    permission_classes = [IsAdminUser]
    throttle_scope = "staff"


class MailUnavailable(APIException):
    status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    default_detail = "The email could not be sent. Try again later."
    default_code = "mail_unavailable"


# --------------------------------------------------------------------------
# Overview and usage
# --------------------------------------------------------------------------
class StaffOverviewView(StaffOnly, APIView):
    """Headline numbers of the platform."""

    def get(self, request):
        now = timezone.now()
        week = now - timedelta(days=7)
        month = now - timedelta(days=30)
        today = _local_midnight(timezone.localdate())

        users = User.objects.aggregate(
            total=Count("pk"),
            new_7d=Count("pk", filter=Q(date_joined__gte=week)),
            staff=Count("pk", filter=Q(is_staff=True)),
            inactive=Count("pk", filter=Q(is_active=False)),
        )
        for key, since in (("active_1d", now - timedelta(days=1)), ("active_7d", week), ("active_30d", month)):
            recent = UsageEvent.objects.filter(user=OuterRef("pk"), created_at__gte=since)
            users[key] = User.objects.filter(Q(last_login__gte=since) | Q(Exists(recent))).count()

        def window(start):
            return {
                f"calls_{start}": Count("pk", filter=AI_CALL & Q(created_at__gte=starts[start])),
                f"cost_{start}": Sum("cost_usd", filter=Q(created_at__gte=starts[start])),
                f"tokens_{start}": Sum(TOKENS, filter=Q(created_at__gte=starts[start])),
            }

        starts = {"today": today, "last_7d": week, "last_30d": month}
        aggregates = {}
        for start in starts:
            aggregates.update(window(start))
        totals = UsageEvent.objects.filter(created_at__gte=min(starts.values())).aggregate(**aggregates)
        ai = {
            start: {
                "calls": totals[f"calls_{start}"] or 0,
                "cost_usd": _money(totals[f"cost_{start}"]),
                "tokens": totals[f"tokens_{start}"] or 0,
            }
            for start in starts
        }

        documents = admin_console.document_pipeline()
        documents["stuck"] = Document.objects.filter(_stuck_q()).count()

        tickets = SupportTicket.objects.aggregate(
            open=Count("pk", filter=Q(status=SupportTicket.Status.OPEN)),
            in_progress=Count("pk", filter=Q(status=SupportTicket.Status.IN_PROGRESS)),
        )
        tickets["unresolved"] = tickets["open"] + tickets["in_progress"]

        # Self-checking tutor: average supported share of checked answers (7d).
        grounding = Message.objects.filter(
            role=Message.Role.ASSISTANT, created_at__gte=week, grounding_score__isnull=False,
        ).aggregate(score=Avg("grounding_score"), answers=Count("pk"))

        return Response({
            "generated_at": now,
            "users": users,
            "content": {
                "courses": Course.objects.count(),
                "documents": documents["total"],
                "quizzes": Quiz.objects.count(),
                "questions_7d": Message.objects.filter(
                    role=Message.Role.USER, created_at__gte=week
                ).count(),
            },
            "documents": documents,
            "ai": ai,
            "refusals": admin_console.refusal_rate(30),
            "grounding": {
                "score_7d": round(grounding["score"], 3) if grounding["score"] is not None else None,
                "answers_7d": grounding["answers"],
            },
            "tickets": tickets,
            "health": admin_console.platform_health(),
            # superuser: may change who is staff and delete staff accounts (the console shows those buttons).
            "features": {"quota": quota_api() is not None, "superuser": bool(request.user.is_superuser)},
        })


class StaffUsageView(StaffOnly, APIView):
    """Per-day usage series for the last ``?days=`` days (1-90, default 30)."""

    def get(self, request):
        raw = request.query_params.get("days", "30")
        try:
            days = int(raw)
        except (TypeError, ValueError):
            raise ValidationError({"days": "Enter a whole number of days."})
        days = max(1, min(MAX_USAGE_DAYS, days))

        first_day = timezone.localdate() - timedelta(days=days - 1)
        events = UsageEvent.objects.filter(created_at__gte=_local_midnight(first_day))

        rows = (
            events.annotate(day=TruncDate("created_at"))
            .values("day")
            .annotate(
                events=Count("pk"),
                ai_calls=Count("pk", filter=AI_CALL),
                cost=Sum("cost_usd"),
                tokens=Sum(TOKENS),
                active_users=Count("user", distinct=True),
            )
            .order_by("day")
        )
        by_day = {str(row["day"]): row for row in rows}
        series = []
        for offset in range(days):
            day = (first_day + timedelta(days=offset)).isoformat()
            row = by_day.get(day, {})
            series.append({
                "date": day,
                "events": row.get("events", 0),
                "ai_calls": row.get("ai_calls", 0),
                "cost_usd": _money(row.get("cost")),
                "tokens": row.get("tokens") or 0,
                "active_users": row.get("active_users", 0),
            })

        top_users = (
            events.values("user", "user__username", "user__email")
            .annotate(cost=Sum("cost_usd"), ai_calls=Count("pk", filter=AI_CALL), tokens=Sum(TOKENS))
            .filter(ai_calls__gt=0)
            .order_by("-cost", "-ai_calls")[:10]
        )
        models = (
            events.filter(AI_CALL).values("ai_model")
            .annotate(calls=Count("pk"), cost=Sum("cost_usd"))
            .order_by("-cost", "-calls")[:10]
        )

        return Response({
            "days": days,
            "series": series,
            "totals": {
                "events": sum(d["events"] for d in series),
                "ai_calls": sum(d["ai_calls"] for d in series),
                "cost_usd": _money(sum(Decimal(str(d["cost_usd"])) for d in series)),
                "tokens": sum(d["tokens"] for d in series),
            },
            "top_users": [
                {
                    "id": row["user"],
                    "username": row["user__username"],
                    "email": row["user__email"],
                    "ai_calls": row["ai_calls"],
                    "cost_usd": _money(row["cost"]),
                    "tokens": row["tokens"] or 0,
                }
                for row in top_users
            ],
            "models": [
                {"ai_model": row["ai_model"] or "unknown", "calls": row["calls"], "cost_usd": _money(row["cost"])}
                for row in models
            ],
            "event_types": admin_console.usage_breakdown(days),
        })


# --------------------------------------------------------------------------
# Users
# --------------------------------------------------------------------------
class StaffUserListView(StaffOnly, generics.ListAPIView):
    """Search, filter (``is_active``, ``is_staff``) and sort every account."""

    serializer_class = StaffUserRowSerializer
    search_fields = ["username", "email", "full_name", "first_name", "last_name"]
    filterset_fields = ["is_active", "is_staff"]
    ordering_fields = [
        "username", "email", "date_joined", "last_login", "last_active_date",
        "last_event_at", "course_count", "document_count", "ai_calls_30d", "cost_30d",
    ]
    ordering = ["-date_joined"]

    def get_queryset(self):
        return annotated_users()


def user_detail_payload(user_id) -> dict:
    """Everything the console shows about one account."""
    user = get_object_or_404(annotated_users(), pk=user_id)
    since = timezone.now() - timedelta(days=30)
    events = UsageEvent.objects.filter(user=user)
    month = events.filter(created_at__gte=since)

    ai = month.aggregate(
        calls=Count("pk", filter=AI_CALL), cost=Sum("cost_usd"),
        tokens_in=Sum("tokens_in"), tokens_out=Sum("tokens_out"),
    )
    labels = dict(UsageEvent.EventType.choices)
    data = StaffUserDetailSerializer(user).data
    data.update({
        "ai_30d": {
            "calls": ai["calls"] or 0,
            "cost_usd": _money(ai["cost"]),
            "tokens_in": ai["tokens_in"] or 0,
            "tokens_out": ai["tokens_out"] or 0,
            "tokens": (ai["tokens_in"] or 0) + (ai["tokens_out"] or 0),
        },
        "usage_by_type": [
            {"event_type": row["event_type"], "label": labels.get(row["event_type"], row["event_type"]), "count": row["n"]}
            for row in month.values("event_type").annotate(n=Count("pk")).order_by("-n")
        ],
        "recent_events": [
            {
                "event_type": e.event_type,
                "label": labels.get(e.event_type, e.event_type),
                "description": e.description,
                "ai_model": e.ai_model,
                "cost_usd": _money(e.cost_usd),
                "created_at": e.created_at,
            }
            for e in events.order_by("-created_at")[:10]
        ],
        "documents_by_status": {
            row["status"]: row["n"]
            for row in Document.objects.filter(owner=user).values("status").annotate(n=Count("pk"))
        },
        "tickets": SupportTicket.objects.filter(user=user).aggregate(
            total=Count("pk"),
            unresolved=Count("pk", filter=Q(status__in=SupportTicket.UNRESOLVED)),
        ),
        "recent_audit": StaffAuditLogSerializer(
            StaffAuditLog.objects.filter(target_type=user._meta.label_lower, target_id=str(user.pk))[:10],
            many=True,
        ).data,
        "quota": _quota_status(user),
        "ai_limits": _limits_payload(user),
    })
    return data


def _quota_status(user):
    api = quota_api()
    if api is None:
        return None
    try:
        value = api[0](user)
    except Exception:  # noqa: BLE001 - optional feature must not break the page
        logger.exception("Could not read the quota status of %s", user.pk)
        return None
    if dataclasses.is_dataclass(value):
        # apps.core.usage.QuotaStatus: the console's "AI quota" panel needs numbers (it was sent
        # as the dataclass's text, so the panel never showed).
        return {
            "questions_used": value.questions_used, "questions_limit": value.questions_limit,
            "generations_used": value.generations_used, "generations_limit": value.generations_limit,
            "cost_used_usd": _money(value.cost_used), "cost_limit_usd": _money(value.cost_limit),
            "exempt": bool(value.exempt), "has_override": bool(value.has_override),
            "resets_at": value.resets_at.isoformat() if value.resets_at else None,
        }
    return value if isinstance(value, (dict, list, int, float, str)) else str(value)


def _limits_payload(user) -> dict:
    """The student's own daily limits (None = the site default) and the defaults."""
    from apps.core.models import AIQuotaOverride

    override = AIQuotaOverride.objects.filter(user=user).first()
    return {
        "daily_question_limit": override.daily_question_limit if override else None,
        "daily_generation_limit": override.daily_generation_limit if override else None,
        "reason": override.reason if override else "",
        "default_question_limit": int(settings.AI_DAILY_QUESTION_LIMIT),
        "default_generation_limit": int(settings.AI_DAILY_GENERATION_LIMIT),
    }


def _limit_text(value, default) -> str:
    return f"the site default ({default})" if value is None else str(value)


class StaffUserDetailView(StaffOnly, APIView):
    def get(self, request, pk):
        return Response(user_detail_payload(pk))


#: Highest daily limit staff may set for one student (a typo guard, not a policy).
MAX_DAILY_LIMIT = 10000


class UserActionSerializer(serializers.Serializer):
    action = serializers.ChoiceField(
        choices=["deactivate", "reactivate", "resend_verification", "reset_quota",
                 "set_limits", "make_staff", "remove_staff", "delete_account"]
    )
    # set_limits: a number, or null for the site default.
    daily_question_limit = serializers.IntegerField(
        required=False, allow_null=True, min_value=0, max_value=MAX_DAILY_LIMIT,
    )
    daily_generation_limit = serializers.IntegerField(
        required=False, allow_null=True, min_value=0, max_value=MAX_DAILY_LIMIT,
    )
    reason = serializers.CharField(required=False, allow_blank=True, max_length=255, trim_whitespace=True)
    # delete_account: the account's username, typed by staff to confirm.
    confirm = serializers.CharField(required=False, allow_blank=True, max_length=150, trim_whitespace=True)


class StaffUserActionView(StaffOnly, APIView):
    """Run one account action.

    ``deactivate``, ``reactivate``, ``resend_verification``, ``reset_quota``,
    ``set_limits`` (``daily_question_limit`` / ``daily_generation_limit``: a
    number or null for the site default, optional ``reason``),
    ``make_staff`` / ``remove_staff`` (superusers only) and ``delete_account``
    (``confirm`` = the username; staff accounts by superusers only).
    """

    def post(self, request, pk):
        serializer = UserActionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        action = serializer.validated_data["action"]
        self.payload = serializer.validated_data

        with transaction.atomic():
            target = get_object_or_404(User.objects.select_for_update(), pk=pk)
            if action == "delete_account":
                message, metadata = self._delete_account(request, target)
                record_staff_action(request, "user.delete_account", target, metadata)
            else:
                message, metadata = getattr(self, f"_{action}")(request, target)
                record_staff_action(request, f"user.{action}", target, metadata)

        logger.info("Staff %s ran %s on user %s", request.user.pk, action, target.pk)
        if action == "delete_account":
            return Response({"detail": message, "user": None, "deleted": True})
        return Response({"detail": message, "user": user_detail_payload(target.pk)})

    @staticmethod
    def _require_superuser(request, what: str) -> None:
        if not request.user.is_superuser:
            raise PermissionDenied(f"Only a superuser can {what}.")

    def _set_limits(self, request, target):
        from apps.core.models import AIQuotaOverride

        fields = [f for f in ("daily_question_limit", "daily_generation_limit") if f in self.payload]
        if not fields:
            raise ValidationError("Give a daily question limit or a daily generation limit (empty = the site default).")
        override, _ = AIQuotaOverride.objects.get_or_create(user=target)
        before = {f: getattr(override, f) for f in fields}
        for field in fields:
            setattr(override, field, self.payload[field])
        reason = self.payload.get("reason", "")
        if reason:
            override.reason = reason[:255]
        override.updated_by = request.user
        override.save()
        after = {f: getattr(override, f) for f in fields}
        limits = _limits_payload(target)
        message = (f"Daily limits of {target.username}: {_limit_text(limits['daily_question_limit'], limits['default_question_limit'])} "
                   f"questions, {_limit_text(limits['daily_generation_limit'], limits['default_generation_limit'])} generations.")
        if target.is_staff:
            message += " (Staff are not limited, so this applies only if they stop being staff.)"
        return message, {"before": before, "after": after, "reason": reason}

    def _make_staff(self, request, target):
        self._require_superuser(request, "change who is staff")
        if target.pk == request.user.pk:
            raise ValidationError("You cannot change your own staff status.")
        if target.is_staff:
            raise ValidationError("This account is already staff.")
        if not target.is_active:
            raise ValidationError("Reactivate this account before making it staff.")
        target.is_staff = True
        target.save(update_fields=["is_staff"])
        return f"{target.username} is now staff and can open the admin console.", {}

    def _remove_staff(self, request, target):
        self._require_superuser(request, "change who is staff")
        if target.pk == request.user.pk:
            raise ValidationError("You cannot change your own staff status.")
        if target.is_superuser:
            raise PermissionDenied("A superuser is always staff; change superusers in the Django admin.")
        if not target.is_staff:
            raise ValidationError("This account is not staff.")
        target.is_staff = False
        target.save(update_fields=["is_staff"])
        return f"{target.username} is no longer staff.", {}

    def _delete_account(self, request, target):
        from apps.accounts.lifecycle import delete_account
        from apps.chat.models import ChatSession

        if target.pk == request.user.pk:
            raise ValidationError("You cannot delete your own account here.")
        if target.is_superuser:
            raise PermissionDenied("Superuser accounts cannot be deleted here.")
        if target.is_staff:
            self._require_superuser(request, "delete a staff account")
        if self.payload.get("confirm", "") != target.username:
            raise ValidationError({"confirm": f"Type the username “{target.username}” to confirm."})
        counts = {
            "courses": Course.objects.filter(owner=target).count(),
            "documents": Document.objects.filter(owner=target).count(),
            "chats": ChatSession.objects.filter(user=target).count(),
            "email": target.email,
        }
        username = target.username
        per_model = delete_account(target)
        counts["rows_deleted"] = sum(per_model.values())
        return f"{username}'s account and all their data were deleted.", counts

    def _deactivate(self, request, target):
        if target.pk == request.user.pk:
            raise ValidationError("You cannot deactivate your own account.")
        if target.is_superuser:
            raise PermissionDenied("Superuser accounts cannot be deactivated here.")
        if target.is_staff and not request.user.is_superuser:
            raise PermissionDenied("Only a superuser can deactivate a staff account.")
        if not target.is_active:
            raise ValidationError("This account is already deactivated.")
        target.is_active = False
        target.save(update_fields=["is_active"])
        revoked = ApiToken.revoke_all(target)
        return f"{target.username} was deactivated.", {"tokens_revoked": revoked}

    def _reactivate(self, request, target):
        if target.is_active:
            raise ValidationError("This account is already active.")
        target.is_active = True
        target.save(update_fields=["is_active"])
        return f"{target.username} was reactivated.", {}

    def _resend_verification(self, request, target):
        if not target.email:
            raise ValidationError("This account has no email address.")
        if is_email_verified(target):
            raise ValidationError("This email address is already verified.")
        if not send_verification_email(target, request):
            raise MailUnavailable()
        return f"A new verification link was sent to {target.email}.", {"email": target.email}

    def _reset_quota(self, request, target):
        api = quota_api()
        if api is None:
            raise ValidationError("Quota management is not available on this server.")
        api[1](target)
        return f"The AI quota of {target.username} was reset.", {}


# --------------------------------------------------------------------------
# Documents
# --------------------------------------------------------------------------
class StaffDocumentListView(StaffOnly, generics.ListAPIView):
    """``?status=failed`` (default) or ``?status=stuck`` documents, newest change first."""

    serializer_class = StaffDocumentSerializer
    search_fields = ["title", "original_filename", "owner__username", "owner__email"]
    ordering_fields = ["updated_at", "created_at", "title"]
    ordering = ["-updated_at"]

    def get_queryset(self):
        wanted = self.request.query_params.get("status", "failed")
        if wanted == "failed":
            condition = Q(status=Document.Status.FAILED)
        elif wanted == "stuck":
            condition = _stuck_q()
        else:
            raise ValidationError({"status": "Use 'failed' or 'stuck'."})
        return Document.objects.filter(condition).select_related("owner", "course")


class StaffDocumentReprocessView(StaffOnly, APIView):
    """Put a failed or stuck document back into the processing queue."""

    def post(self, request, pk):
        with transaction.atomic():
            document = get_object_or_404(Document.objects.select_for_update(), pk=pk)
            stuck = document.status in (Document.Status.PENDING, Document.Status.PROCESSING) and (
                document.updated_at < _stuck_cutoff()
            )
            if document.status != Document.Status.FAILED and not stuck:
                raise ValidationError("Only failed or stuck documents can be reprocessed.")
            metadata = {
                "previous_status": document.status,
                "previous_message": document.status_message[:200],
            }
            document.status = Document.Status.PENDING
            document.progress = 0
            document.status_message = "Queued for reprocessing by staff."
            document.save(update_fields=["status", "progress", "status_message", "updated_at"])
            record_staff_action(request, "document.reprocess", document, metadata)

        # Outside the transaction: inline processing (no broker) can be slow.
        enqueue_processing(document)
        document = Document.objects.select_related("owner", "course").get(pk=document.pk)
        return Response(StaffDocumentSerializer(document).data, status=status.HTTP_202_ACCEPTED)


# --------------------------------------------------------------------------
# Support inbox
# --------------------------------------------------------------------------
class StaffTicketListView(StaffOnly, generics.ListAPIView):
    """Every ticket; ``?status=`` (a status or ``unresolved``), ``?category=``, ``?search=``."""

    serializer_class = StaffTicketSerializer
    search_fields = ["subject", "message", "user__username", "user__email"]
    ordering_fields = ["created_at", "updated_at", "status"]
    ordering = ["-created_at"]

    def get_queryset(self):
        queryset = SupportTicket.objects.select_related("user", "replied_by")
        wanted = self.request.query_params.get("status")
        if wanted == "unresolved":
            queryset = queryset.filter(status__in=SupportTicket.UNRESOLVED)
        elif wanted:
            if wanted not in SupportTicket.Status.values:
                raise ValidationError({"status": "Unknown status."})
            queryset = queryset.filter(status=wanted)
        category = self.request.query_params.get("category")
        if category:
            if category not in SupportTicket.Category.values:
                raise ValidationError({"category": "Unknown category."})
            queryset = queryset.filter(category=category)
        return queryset


class StaffTicketDetailView(StaffOnly, APIView):
    """Read a ticket, or change its status and/or reply (the reply is emailed)."""

    def get(self, request, pk):
        ticket = get_object_or_404(SupportTicket.objects.select_related("user", "replied_by"), pk=pk)
        return Response(StaffTicketSerializer(ticket).data)

    def patch(self, request, pk):
        serializer = StaffTicketUpdateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        replied = False

        with transaction.atomic():
            ticket = get_object_or_404(
                SupportTicket.objects.select_for_update().select_related("user"), pk=pk
            )
            metadata = {}
            new_reply = data.get("staff_reply")
            if new_reply is not None:
                new_reply = new_reply.strip()
                if new_reply != ticket.staff_reply:
                    ticket.staff_reply = new_reply
                    ticket.replied_by = request.user if new_reply else None
                    ticket.replied_at = timezone.now() if new_reply else None
                    replied = bool(new_reply)
                    metadata["reply_changed"] = True

            new_status = data.get("status")
            if new_status is None and replied and ticket.status == SupportTicket.Status.OPEN:
                new_status = SupportTicket.Status.IN_PROGRESS
            if new_status and new_status != ticket.status:
                metadata["status"] = [ticket.status, new_status]
                ticket.status = new_status

            if metadata:
                metadata["replied"] = replied
                ticket.save()
                record_staff_action(request, "ticket.update", ticket, metadata)

        email_sent = send_reply_email(ticket) if replied else False
        if replied:
            notify_reply_in_app(ticket)
        ticket = SupportTicket.objects.select_related("user", "replied_by").get(pk=ticket.pk)
        return Response({**StaffTicketSerializer(ticket).data, "email_sent": email_sent})


# --------------------------------------------------------------------------
# Audit log
# --------------------------------------------------------------------------
class StaffAuditListView(StaffOnly, generics.ListAPIView):
    """Every staff change, newest first; filter by action/target/actor."""

    serializer_class = StaffAuditLogSerializer
    queryset = StaffAuditLog.objects.all()
    filterset_fields = ["action", "target_type", "target_id", "actor"]
    search_fields = ["actor_repr", "action", "target_repr"]
    ordering_fields = ["created_at"]
    ordering = ["-created_at"]


# --------------------------------------------------------------------------
# Announcements
# --------------------------------------------------------------------------
class AnnouncementSerializer(serializers.Serializer):
    title = serializers.CharField(max_length=120, trim_whitespace=True)
    body = serializers.CharField(max_length=1000, required=False, allow_blank=True, trim_whitespace=True)
    url = serializers.CharField(max_length=300, required=False, allow_blank=True, trim_whitespace=True)
    audience = serializers.ChoiceField(choices=["students", "everyone"], default="students")

    def validate_url(self, value):
        if value and not value.startswith("#/"):
            raise serializers.ValidationError("Use a page of StudyMate, such as #/planner.")
        return value


def _announcement_row(announcement) -> dict:
    return {
        "id": announcement.pk, "title": announcement.title, "body": announcement.body, "url": announcement.url,
        "audience": announcement.audience, "audience_label": announcement.get_audience_display(),
        "recipients": announcement.recipients, "created_by": announcement.created_by_repr,
        "created_at": announcement.created_at,
    }


class StaffAnnouncementView(StaffOnly, APIView):
    """``GET``: the last 50 announcements. ``POST``: send one to every active student (or everyone).

    Each recipient gets an in-app notification (no email, no push); ``dedupe_key``
    ``announcement:<pk>`` makes a retried send idempotent.
    """

    BATCH = 500

    def get(self, request):
        from apps.notifications.models import Announcement

        return Response({"results": [_announcement_row(a) for a in Announcement.objects.all()[:50]]})

    def post(self, request):
        from apps.notifications.models import Announcement, Notification

        serializer = AnnouncementSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        audience = User.objects.filter(is_active=True)
        if data["audience"] == "students":
            audience = audience.filter(is_staff=False)

        with transaction.atomic():
            announcement = Announcement.objects.create(
                title=data["title"], body=data.get("body", ""), url=data.get("url", ""), audience=data["audience"],
                created_by=request.user, created_by_repr=request.user.get_username(),
            )
            sent = 0
            batch = []
            for user_id in audience.values_list("pk", flat=True).iterator(chunk_size=self.BATCH):
                batch.append(Notification(
                    user_id=user_id, kind=Notification.Kind.SYSTEM, title=announcement.title,
                    body=announcement.body, url=announcement.url, dedupe_key=announcement.dedupe_key,
                    data={"announcement": announcement.pk},
                ))
                if len(batch) >= self.BATCH:
                    Notification.objects.bulk_create(batch, ignore_conflicts=True)
                    sent += len(batch)
                    batch = []
            if batch:
                Notification.objects.bulk_create(batch, ignore_conflicts=True)
                sent += len(batch)
            announcement.recipients = sent
            announcement.save(update_fields=["recipients"])
            record_staff_action(request, "announcement.send", announcement,
                                {"audience": announcement.audience, "recipients": sent})

        logger.info("Staff %s sent announcement %s to %d users", request.user.pk, announcement.pk, sent)
        noun = "student" if announcement.audience == "students" else "user"
        return Response(
            {"detail": f"Sent to {sent} {noun}{'' if sent == 1 else 's'}.", "announcement": _announcement_row(announcement)},
            status=status.HTTP_201_CREATED,
        )

