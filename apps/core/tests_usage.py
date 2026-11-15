"""Tests for AI cost accounting, daily quotas and the platform spend alert."""

from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone as dt_timezone
from decimal import Decimal
from io import StringIO
from types import SimpleNamespace
from unittest import mock

from django.contrib.auth import get_user_model
from django.core import mail
from django.core.cache import cache
from django.core.management import call_command
from django.http import HttpResponse
from django.test import RequestFactory, SimpleTestCase, TestCase, override_settings

from apps.ai_engine.gemini_client import FALLBACK_MODEL_NAME, GeminiClient
from apps.core import usage
from apps.core.middleware import AIUsageMiddleware
from apps.core.models import AIQuotaOverride, AISpendAlert, UsageEvent

User = get_user_model()

PRICES = {"gemini-test": (1.0, 2.0), "embed-test": (0.5, 0.0), "local-fallback": (0.0, 0.0)}


# ---------------------------------------------------------------------------
# Pricing and token estimates
# ---------------------------------------------------------------------------
@override_settings(AI_MODEL_PRICES=PRICES)
class PricingTests(SimpleTestCase):
    def test_cost_uses_per_million_token_prices(self):
        self.assertEqual(
            usage.compute_cost("gemini-test", 1_000_000, 500_000), Decimal("2.000000")
        )

    def test_models_prefix_is_ignored(self):
        self.assertEqual(usage.compute_cost("models/embed-test", 2_000_000, 0), Decimal("1.000000"))

    def test_unknown_and_fallback_models_cost_nothing(self):
        self.assertEqual(usage.compute_cost("mystery-model", 10_000, 10_000), Decimal("0"))
        self.assertEqual(usage.compute_cost(FALLBACK_MODEL_NAME, 10_000, 10_000), Decimal("0"))

    def test_tokens_are_estimated_at_four_characters_each(self):
        self.assertEqual(usage.estimate_tokens(""), 0)
        self.assertEqual(usage.estimate_tokens("a" * 8), 2)
        self.assertEqual(usage.estimate_tokens("abc"), 1)
        self.assertEqual(usage.estimate_tokens(["abcd", "abcdefgh"]), 3)

    def test_env_price_override_merges_and_rejects_garbage(self):
        from studymate.settings_parts.ai_limits import DEFAULT_MODEL_PRICES, model_prices_from_env

        merged = model_prices_from_env('{"models/new-model": [1, 3]}')
        self.assertEqual(merged["new-model"], (1.0, 3.0))
        self.assertIn("gemini-2.0-flash", merged)
        self.assertEqual(model_prices_from_env("not json"), DEFAULT_MODEL_PRICES)
        self.assertEqual(model_prices_from_env('{"x": 5}'), DEFAULT_MODEL_PRICES)


@override_settings(AI_MODEL_PRICES=PRICES)
class CollectorTests(SimpleTestCase):
    def test_calls_are_collected_only_inside_the_context(self):
        usage.note_model_call("generate", "gemini-test", 10, 5)  # no collector: ignored
        with usage.track_ai_usage() as collector:
            usage.note_model_call("generate", "gemini-test", 10, 5)
        usage.note_model_call("generate", "gemini-test", 10, 5)
        self.assertEqual(len(collector.calls), 1)
        self.assertIsNone(usage.current_collector())

    def test_innermost_collector_receives_the_call(self):
        with usage.track_ai_usage() as outer:
            with usage.track_ai_usage() as inner:
                usage.note_model_call("embed", "embed-test", 4, 0)
            usage.note_model_call("generate", "gemini-test", 1, 1)
        self.assertEqual([c.operation for c in inner.calls], ["embed"])
        self.assertEqual([c.operation for c in outer.calls], ["generate"])

    def test_a_collector_can_be_reactivated(self):
        collector = usage.UsageCollector()
        with collector.activate():
            usage.note_model_call("embed_query", "embed-test", 3, 0)
        with collector.activate():
            usage.note_model_call("generate_stream", "gemini-test", 3, 9)
        self.assertEqual(len(collector.calls), 2)


# ---------------------------------------------------------------------------
# Central instrumentation of the Gemini client
# ---------------------------------------------------------------------------
def _usage(prompt=1000, output=500, thoughts=100):
    return SimpleNamespace(
        prompt_token_count=prompt, candidates_token_count=output, thoughts_token_count=thoughts
    )


class _FakeModels:
    def __init__(self, metadata=True):
        self.metadata = metadata

    def generate_content(self, **kwargs):
        return SimpleNamespace(
            text='{"ok": true}', candidates=None,
            usage_metadata=_usage() if self.metadata else None,
        )

    def generate_content_stream(self, **kwargs):
        yield SimpleNamespace(text="Hello ", candidates=None, usage_metadata=None)
        yield SimpleNamespace(
            text="world", candidates=None,
            usage_metadata=_usage(200, 50, 0) if self.metadata else None,
        )

    def embed_content(self, **kwargs):
        contents = kwargs["contents"]
        count = len(contents) if isinstance(contents, list) else 1
        return SimpleNamespace(embeddings=[SimpleNamespace(values=[0.1, 0.2])] * count)


@override_settings(AI_MODEL_PRICES=PRICES, AI_FALLBACK_ENABLED=False)
class GeminiInstrumentationTests(SimpleTestCase):
    def _client(self, metadata=True):
        client = GeminiClient(api_key="test-key", text_model="gemini-test", embed_model="models/embed-test")
        patcher = mock.patch.object(
            GeminiClient, "_get_client", return_value=SimpleNamespace(models=_FakeModels(metadata))
        )
        patcher.start()
        self.addCleanup(patcher.stop)
        return client

    def test_generate_records_the_reported_usage(self):
        client = self._client()
        with usage.track_ai_usage() as collector:
            client.generate("hello")
        (call,) = collector.calls
        self.assertEqual((call.operation, call.model), ("generate", "gemini-test"))
        # Thinking tokens are billed as output.
        self.assertEqual((call.tokens_in, call.tokens_out), (1000, 600))
        self.assertEqual(call.cost_usd, Decimal("0.002200"))
        self.assertFalse(call.estimated)

    def test_generate_with_usage_records_once(self):
        client = self._client()
        with usage.track_ai_usage() as collector:
            _text, tokens_in, tokens_out = client.generate_with_usage("hello")
        self.assertEqual(len(collector.calls), 1)
        self.assertEqual((tokens_in, tokens_out), (1000, 600))

    def test_streaming_records_usage_from_the_final_chunk(self):
        client = self._client()
        with usage.track_ai_usage() as collector:
            text = "".join(client.generate_stream("hello"))
        self.assertEqual(text, "Hello world")
        (call,) = collector.calls
        self.assertEqual((call.operation, call.tokens_in, call.tokens_out), ("generate_stream", 200, 50))

    def test_structured_generation_is_recorded(self):
        client = self._client()
        with usage.track_ai_usage() as collector:
            client.generate_structured("give json", schema={"type": "object"})
        self.assertEqual([c.operation for c in collector.calls], ["generate_structured"])

    def test_missing_metadata_is_estimated_from_text(self):
        client = self._client(metadata=False)
        with usage.track_ai_usage() as collector:
            client.generate("x" * 400, system_instruction="y" * 40)
        (call,) = collector.calls
        self.assertTrue(call.estimated)
        self.assertEqual(call.tokens_in, 110)
        self.assertEqual(call.tokens_out, usage.estimate_tokens('{"ok": true}'))

    def test_embeddings_are_recorded_with_estimated_tokens(self):
        client = self._client()
        with usage.track_ai_usage() as collector:
            client.embed(["abcd" * 10, "abcd" * 5])
            client.embed_query("abcd" * 3)
        self.assertEqual([c.operation for c in collector.calls], ["embed", "embed_query"])
        self.assertEqual([c.tokens_in for c in collector.calls], [15, 3])
        self.assertEqual(collector.calls[0].model, "embed-test")
        self.assertEqual(collector.calls[0].cost_usd, Decimal("0.000008"))

    @override_settings(AI_FALLBACK_ENABLED=True)
    def test_the_local_fallback_is_recorded_at_zero_cost(self):
        client = GeminiClient(api_key="")
        with usage.track_ai_usage() as collector:
            client.generate("STUDENT QUESTION:\nWhat is a thread?")
            client.embed_query("thread")
        self.assertEqual({c.model for c in collector.calls}, {FALLBACK_MODEL_NAME})
        self.assertTrue(all(c.cost_usd == 0 for c in collector.calls))
        self.assertGreater(collector.calls[0].tokens_in, 0)


# ---------------------------------------------------------------------------
# Recording and aggregation
# ---------------------------------------------------------------------------
@override_settings(AI_MODEL_PRICES=PRICES, AI_DAILY_PLATFORM_BUDGET_USD=0)
class RecordUsageTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("acct", "acct@example.com", "pw-12345678")

    def test_collector_totals_are_written_to_one_event(self):
        with usage.track_ai_usage() as collector:
            usage.note_model_call("embed_query", "embed-test", 10, 0)
            usage.note_model_call("generate", "gemini-test", 1000, 500)
        event = usage.record_ai_usage(
            self.user, UsageEvent.EventType.CHAT_QUESTION, collector=collector,
            description="q", metadata={"status": "grounded"},
        )
        event.refresh_from_db()
        self.assertEqual(event.ai_model, "gemini-test")
        self.assertEqual((event.tokens_in, event.tokens_out), (1010, 500))
        self.assertEqual(event.cost_usd, Decimal("0.002005"))
        self.assertEqual(event.metadata["status"], "grounded")
        self.assertEqual(event.metadata["ai_usage"]["calls"], 2)
        self.assertIn("embed-test", event.metadata["ai_usage"]["by_model"])
        self.assertEqual(collector.calls, [], "recorded calls are claimed")

    def test_event_without_model_calls_costs_nothing(self):
        event = usage.record_ai_usage(self.user, UsageEvent.EventType.SUMMARY)
        self.assertEqual((event.ai_model, event.cost_usd), ("", Decimal("0")))

    def test_user_and_platform_totals(self):
        other = User.objects.create_user("other", "other@example.com", "pw-12345678")
        for owner, cost in ((self.user, "0.010000"), (self.user, "0.020000"), (other, "0.500000")):
            UsageEvent.objects.create(
                user=owner, event_type=UsageEvent.EventType.CHAT_QUESTION,
                ai_model="gemini-test", tokens_in=10, tokens_out=5, cost_usd=Decimal(cost),
            )
        since = usage.day_window()[0]
        totals = usage.user_ai_usage(self.user, since)
        self.assertEqual(totals["cost_usd"], Decimal("0.030000"))
        self.assertEqual((totals["calls"], totals["tokens_in"], totals["tokens_out"]), (2, 20, 10))
        self.assertEqual(usage.platform_ai_cost(since), Decimal("0.530000"))


# ---------------------------------------------------------------------------
# Daily quotas
# ---------------------------------------------------------------------------
def _event(user, kind, cost="0", when=None):
    event = UsageEvent.objects.create(user=user, event_type=kind, cost_usd=Decimal(cost))
    if when is not None:
        UsageEvent.objects.filter(pk=event.pk).update(created_at=when)
    return event


@override_settings(
    AI_DAILY_QUESTION_LIMIT=2, AI_DAILY_GENERATION_LIMIT=1, AI_DAILY_COST_LIMIT_USD=0.5,
    AI_DAILY_PLATFORM_BUDGET_USD=0, TIME_ZONE="Asia/Dhaka",
)
class QuotaTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("quota", "quota@example.com", "pw-12345678")

    def test_status_reports_today_usage_and_limits(self):
        _event(self.user, UsageEvent.EventType.CHAT_QUESTION, "0.010000")
        _event(self.user, UsageEvent.EventType.FLASHCARDS_GENERATED)
        _event(self.user, UsageEvent.EventType.LOGIN)
        status = usage.get_quota_status(self.user).as_dict()
        self.assertFalse(status["exempt"])
        self.assertEqual(status["questions"], {"used": 1, "limit": 2, "remaining": 1})
        self.assertEqual(status["generations"], {"used": 1, "limit": 1, "remaining": 0})
        self.assertAlmostEqual(status["cost_usd"]["used"], 0.01)
        self.assertEqual(status["cost_usd"]["limit"], 0.5)
        self.assertIn("resets_at", status)

    def test_question_limit_blocks_with_details(self):
        _event(self.user, UsageEvent.EventType.CHAT_QUESTION)
        usage.enforce_quota(self.user, usage.QUESTION)
        _event(self.user, UsageEvent.EventType.CHAT_QUESTION)
        with self.assertRaises(usage.QuotaExceeded) as ctx:
            usage.enforce_quota(self.user, usage.QUESTION)
        exc = ctx.exception
        self.assertEqual((exc.kind, exc.limit, exc.used), ("questions", 2, 2))
        self.assertEqual(exc.resets_at, usage.day_window()[1])
        # Generations are counted separately.
        usage.enforce_quota(self.user, usage.GENERATION)

    def test_every_generation_type_counts(self):
        for kind in usage.GENERATION_EVENT_TYPES:
            UsageEvent.objects.all().delete()
            _event(self.user, kind)
            with self.assertRaises(usage.QuotaExceeded, msg=kind):
                usage.enforce_quota(self.user, usage.GENERATION)

    def test_cost_limit_blocks_questions_and_generations(self):
        _event(self.user, UsageEvent.EventType.CHAT_QUESTION, "0.300000")
        _event(self.user, UsageEvent.EventType.DOCUMENT_PROCESSED, "0.250000")
        for kind in (usage.QUESTION, usage.GENERATION):
            with self.assertRaises(usage.QuotaExceeded) as ctx:
                usage.enforce_quota(self.user, kind)
            self.assertEqual(ctx.exception.kind, "cost")
            self.assertEqual(ctx.exception.used, Decimal("0.550000"))

    def test_staff_are_exempt(self):
        self.user.is_staff = True
        self.user.save()
        for _ in range(5):
            _event(self.user, UsageEvent.EventType.CHAT_QUESTION, "1.000000")
        status = usage.enforce_quota(self.user, usage.QUESTION)
        self.assertTrue(status.exempt)
        self.assertTrue(status.as_dict()["exempt"])

    def test_override_replaces_only_the_limits_it_sets(self):
        AIQuotaOverride.objects.create(user=self.user, daily_question_limit=5, reason="TA")
        for _ in range(3):
            _event(self.user, UsageEvent.EventType.CHAT_QUESTION)
        status = usage.enforce_quota(self.user, usage.QUESTION)
        self.assertEqual(status.questions_limit, 5)
        self.assertEqual(status.generations_limit, 1)
        self.assertEqual(status.cost_limit, Decimal("0.5"))

    def test_reset_restarts_today_count(self):
        admin = User.objects.create_user("boss", "boss@example.com", "pw-12345678", is_staff=True)
        _event(self.user, UsageEvent.EventType.CHAT_QUESTION, "0.600000")
        _event(self.user, UsageEvent.EventType.CHAT_QUESTION)
        with self.assertRaises(usage.QuotaExceeded):
            usage.enforce_quota(self.user, usage.QUESTION)
        override = usage.reset_quota(self.user, by=admin, reason="exam week")
        self.assertIsNotNone(override.reset_at)
        self.assertEqual(override.updated_by, admin)
        status = usage.enforce_quota(self.user, usage.QUESTION)
        self.assertEqual(status.questions_used, 0)
        self.assertEqual(status.cost_used, Decimal("0"))

    def test_day_boundary_uses_the_site_time_zone(self):
        # 2026-11-11 19:00 UTC is 01:00 on the 12th in Dhaka (UTC+6).
        now = datetime(2026, 11, 11, 19, 0, tzinfo=dt_timezone.utc)
        _event(self.user, UsageEvent.EventType.CHAT_QUESTION,
               when=datetime(2026, 11, 11, 17, 30, tzinfo=dt_timezone.utc))  # 23:30 on the 11th
        _event(self.user, UsageEvent.EventType.CHAT_QUESTION,
               when=datetime(2026, 11, 11, 18, 30, tzinfo=dt_timezone.utc))  # 00:30 on the 12th
        with mock.patch("apps.core.usage.timezone.now", return_value=now):
            status = usage.get_quota_status(self.user)
        self.assertEqual(status.questions_used, 1)
        self.assertEqual(status.resets_at, datetime(2026, 11, 12, 18, 0, tzinfo=dt_timezone.utc))


# ---------------------------------------------------------------------------
# Platform spend alert
# ---------------------------------------------------------------------------
@override_settings(
    AI_MODEL_PRICES=PRICES, AI_DAILY_PLATFORM_BUDGET_USD=0.001,
    ADMINS=["ops@example.com"],
    EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
)
class SpendAlertTests(TestCase):
    def setUp(self):
        cache.clear()
        self.user = User.objects.create_user("spender", "spender@example.com", "pw-12345678")

    def _spend(self, tokens_in):
        with usage.track_ai_usage() as collector:
            usage.note_model_call("generate", "gemini-test", tokens_in, 0)
        usage.record_ai_usage(self.user, UsageEvent.EventType.CHAT_QUESTION, collector=collector)

    def test_no_alert_below_budget(self):
        self._spend(100)  # $0.0001
        self.assertEqual(len(mail.outbox), 0)

    def test_alert_is_emailed_once_per_day(self):
        self._spend(1000)  # $0.001 reaches the budget
        self._spend(1000)
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn("budget", mail.outbox[0].subject.lower())
        self.assertEqual(mail.outbox[0].to, ["ops@example.com"])
        self.assertEqual(AISpendAlert.objects.count(), 1)

    def test_database_guard_survives_a_cache_flush(self):
        self._spend(1000)
        cache.clear()
        self._spend(1000)
        self.assertEqual(len(mail.outbox), 1)


# ---------------------------------------------------------------------------
# Catch-all middleware and the cost report
# ---------------------------------------------------------------------------
@override_settings(AI_MODEL_PRICES=PRICES, AI_DAILY_PLATFORM_BUDGET_USD=0)
class AIUsageMiddlewareTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("mw", "mw@example.com", "pw-12345678")
        self.factory = RequestFactory()

    def _run(self, view, user):
        request = self.factory.post("/api/somewhere/")
        request.user = user
        return AIUsageMiddleware(view)(request)

    def test_unclaimed_calls_are_recorded_for_the_user(self):
        def view(request):
            usage.note_model_call("generate", "gemini-test", 1000, 0)
            return HttpResponse("ok")

        self._run(view, self.user)
        event = UsageEvent.objects.get(user=self.user)
        self.assertEqual(event.event_type, UsageEvent.EventType.AI_CALL)
        self.assertEqual(event.cost_usd, Decimal("0.001000"))
        self.assertIn("/api/somewhere/", event.description)

    def test_free_unclaimed_calls_are_only_logged(self):
        # A free call (e.g. a query embedding for search) is not worth an
        # activity row; it is logged instead.
        def view(request):
            usage.note_model_call("embed_query", "local-fallback", 50, 0)
            return HttpResponse("ok")

        with self.assertLogs("studymate.ai.usage", level="INFO") as logs:
            self._run(view, self.user)
        self.assertEqual(UsageEvent.objects.count(), 0)
        self.assertIn("embed_query", "\n".join(logs.output))

    def test_claimed_calls_are_not_recorded_twice(self):
        def view(request):
            with usage.track_ai_usage() as collector:
                usage.note_model_call("generate", "gemini-test", 10, 0)
            usage.record_ai_usage(request.user, UsageEvent.EventType.SUMMARY, collector=collector)
            return HttpResponse("ok")

        self._run(view, self.user)
        self.assertEqual(UsageEvent.objects.filter(user=self.user).count(), 1)

    def test_anonymous_requests_record_nothing(self):
        from django.contrib.auth.models import AnonymousUser

        def view(request):
            usage.note_model_call("generate", "gemini-test", 10, 0)
            return HttpResponse("ok")

        self._run(view, AnonymousUser())
        self.assertEqual(UsageEvent.objects.count(), 0)


@override_settings(AI_DAILY_PLATFORM_BUDGET_USD=0)
class CostReportCommandTests(TestCase):
    def test_report_shows_windows_and_top_users(self):
        heavy = User.objects.create_user("heavy", "heavy@example.com", "pw-12345678")
        light = User.objects.create_user("light", "light@example.com", "pw-12345678")
        UsageEvent.objects.create(user=heavy, event_type=UsageEvent.EventType.CHAT_QUESTION,
                                  ai_model="gemini-test", tokens_in=100, tokens_out=50,
                                  cost_usd=Decimal("0.030000"))
        UsageEvent.objects.create(user=light, event_type=UsageEvent.EventType.SUMMARY,
                                  ai_model="gemini-test", tokens_in=10, tokens_out=5,
                                  cost_usd=Decimal("0.001000"))
        old = UsageEvent.objects.create(user=light, event_type=UsageEvent.EventType.SUMMARY,
                                        ai_model="gemini-test", cost_usd=Decimal("9.000000"))
        UsageEvent.objects.filter(pk=old.pk).update(created_at=old.created_at - timedelta(days=40))

        out = StringIO()
        call_command("ai_cost_report", stdout=out)
        report = out.getvalue()
        for label in ("Today", "Last 7 days", "Last 30 days", "Top 10 users"):
            self.assertIn(label, report)
        self.assertIn("$0.0310", report)
        self.assertNotIn("$9.0", report)
        self.assertLess(report.index("heavy"), report.index("light"))


class LatestAliasPriceTests(SimpleTestCase):
    def test_the_default_model_alias_is_priced(self):
        # The app's default model is "gemini-flash-lite-latest"; unpriced it
        # recorded every call at 0 and undercounted the spend dashboard and caps.
        from apps.core.usage import model_price

        for alias, version in (("gemini-flash-lite-latest", "gemini-2.5-flash-lite"),
                               ("gemini-flash-latest", "gemini-2.5-flash"),
                               ("gemini-pro-latest", "gemini-2.5-pro")):
            self.assertEqual(model_price(alias), model_price(version), alias)
            self.assertGreater(model_price(alias)[0], 0, alias)

