"""Tests for the OpenRouter provider and the provider chain of the AI client.

No test talks to the network: ``requests.post`` is replaced by fakes.
"""

from __future__ import annotations

import json
from unittest import mock

import requests
from django.core.cache import cache
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse

from apps.ai_engine import openrouter
from apps.ai_engine.gemini_client import (
    FALLBACK_MODEL_NAME,
    GeminiClient,
    configured_provider,
    extract_first_json,
    provider_status,
)
from apps.ai_engine.openrouter import (
    OpenRouterError,
    OpenRouterProvider,
    display_name,
    iter_sse_events,
)
from apps.ai_engine.schemas import SummaryOutput
from apps.core import usage as ai_usage

OR_SETTINGS = dict(
    OPENROUTER_API_KEY="test-key",
    OPENROUTER_MODELS=["vendor/model-a:free", "openrouter/free"],
    OPENROUTER_MAX_RETRIES=2,
    OPENROUTER_MAX_RETRY_WAIT=8.0,
    OPENROUTER_BREAKER_THRESHOLD=3,
    OPENROUTER_BREAKER_COOLDOWN=60,
    AI_HTTP_PROXY="socks5h://127.0.0.1:9050",
    AI_PROVIDER="auto",
    GEMINI_API_KEY="",
    AI_FALLBACK_ENABLED=True,
)


class FakeResponse:
    def __init__(self, status=200, data=None, lines=None, headers=None, break_after=None):
        self.status_code = status
        self._data = data
        self._lines = lines or []
        self.headers = headers or {}
        self._break_after = break_after
        self.closed = False

    def json(self):
        if self._data is None:
            raise ValueError("no json")
        return self._data

    def iter_lines(self):
        for index, line in enumerate(self._lines):
            if self._break_after is not None and index == self._break_after:
                raise requests.ConnectionError("connection reset")
            yield line.encode("utf-8")

    def close(self):
        self.closed = True


def ok(text="Hello", model="vendor/model-a:free", usage=(12, 5)):
    data = {"model": model, "choices": [{"message": {"role": "assistant", "content": text}}]}
    if usage:
        data["usage"] = {"prompt_tokens": usage[0], "completion_tokens": usage[1]}
    return FakeResponse(200, data)


def sse(*pieces, model="vendor/model-a:free", usage=(20, 4), extra=None):
    lines = [": OPENROUTER PROCESSING", ""]
    for piece in pieces:
        lines.append("data: " + json.dumps({"model": model, "choices": [{"delta": {"content": piece}}]}))
        lines.append("")
    lines.extend(extra or [])
    if usage:
        lines.append("data: " + json.dumps({
            "model": model, "choices": [{"delta": {}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": usage[0], "completion_tokens": usage[1]},
        }))
    lines.append("data: [DONE]")
    return FakeResponse(200, lines=lines)


class SseParsingTests(SimpleTestCase):
    def test_comments_blank_lines_bad_json_and_done(self):
        lines = [
            b": OPENROUTER PROCESSING", b"", b'data: {"a": 1}', b"data: not json",
            b"event: ping", b'data: {"a": 2}\r', b"data: [DONE]", b'data: {"a": 3}',
        ]
        self.assertEqual(list(iter_sse_events(lines)), [{"a": 1}, {"a": 2}])

    def test_display_name(self):
        self.assertEqual(display_name("nvidia/nemotron-3-ultra-550b-a55b:free"), "nemotron-3-ultra (free)")
        self.assertEqual(display_name("google/gemma-4-31b-it:free"), "gemma-4-it (free)")
        self.assertEqual(display_name("gemini-2.0-flash"), "gemini-2.0-flash")


@override_settings(**OR_SETTINGS)
class OpenRouterProviderTests(SimpleTestCase):
    def setUp(self):
        sleep = mock.patch("apps.ai_engine.openrouter.time.sleep")
        self.sleep = sleep.start()
        self.addCleanup(sleep.stop)

    def test_request_shape_and_served_model(self):
        with mock.patch("apps.ai_engine.openrouter.requests.post", return_value=ok()) as post:
            result = OpenRouterProvider().complete([{"role": "user", "content": "Hi"}], json_output=True)
        self.assertEqual((result.text, result.model, result.tokens_in, result.tokens_out), ("Hello", "vendor/model-a:free", 12, 5))
        self.assertTrue(result.reported)
        kwargs = post.call_args.kwargs
        self.assertEqual(kwargs["headers"]["X-Title"], "StudyMate")
        self.assertEqual(kwargs["headers"]["Authorization"], "Bearer test-key")
        self.assertEqual(kwargs["json"]["models"], ["vendor/model-a:free", "openrouter/free"])
        self.assertEqual(kwargs["json"]["response_format"], {"type": "json_object"})
        self.assertEqual(kwargs["proxies"]["https"], "socks5h://127.0.0.1:9050")

    def test_429_is_retried_after_the_requested_delay(self):
        limited = FakeResponse(429, {"error": {"code": 429, "message": "Rate limit exceeded"}}, headers={"Retry-After": "2"})
        with mock.patch("apps.ai_engine.openrouter.requests.post", side_effect=[limited, ok()]) as post:
            result = OpenRouterProvider().complete([{"role": "user", "content": "Hi"}])
        self.assertEqual(result.text, "Hello")
        self.assertEqual(post.call_count, 2)
        self.sleep.assert_called_once_with(2.0)

    def test_a_long_retry_after_gives_up_at_once(self):
        limited = FakeResponse(429, {"error": {"message": "daily limit"}}, headers={"Retry-After": "3600"})
        with mock.patch("apps.ai_engine.openrouter.requests.post", return_value=limited) as post:
            with self.assertRaises(OpenRouterError) as ctx:
                OpenRouterProvider().complete([{"role": "user", "content": "Hi"}])
        self.assertEqual(post.call_count, 1)
        self.assertEqual(ctx.exception.status_code, 429)
        self.sleep.assert_not_called()

    def test_5xx_and_network_errors_retry_with_backoff_then_fail(self):
        failures = [FakeResponse(503, {}), requests.ConnectionError("down"), FakeResponse(502, None)]
        with mock.patch("apps.ai_engine.openrouter.requests.post", side_effect=failures) as post:
            with self.assertRaises(OpenRouterError) as ctx:
                OpenRouterProvider().complete([{"role": "user", "content": "Hi"}])
        self.assertEqual(post.call_count, 3)
        self.assertEqual(self.sleep.call_count, 2)
        self.assertNotIn("test-key", str(ctx.exception))

    def test_a_bad_request_is_not_retried(self):
        with mock.patch("apps.ai_engine.openrouter.requests.post", return_value=FakeResponse(400, {"error": {"message": "bad"}})) as post:
            with self.assertRaises(OpenRouterError) as ctx:
                OpenRouterProvider().complete([{"role": "user", "content": "Hi"}])
        self.assertEqual(post.call_count, 1)
        self.assertFalse(ctx.exception.counts_as_outage)

    def test_an_error_body_with_status_200_and_an_empty_answer_fail(self):
        for body in ({"error": {"code": 502, "message": "upstream"}}, {"choices": [{"message": {"content": ""}}]}):
            with mock.patch("apps.ai_engine.openrouter.requests.post", return_value=FakeResponse(200, body)):
                with self.assertRaises(OpenRouterError):
                    OpenRouterProvider(models=["m"]).complete([{"role": "user", "content": "Hi"}])

    def test_stream_yields_text_and_reports_usage(self):
        result = openrouter.StreamResult()
        with mock.patch("apps.ai_engine.openrouter.requests.post", return_value=sse("Hel", "lo")) as post:
            pieces = list(OpenRouterProvider().stream([{"role": "user", "content": "Hi"}], result=result))
        self.assertEqual(pieces, ["Hel", "lo"])
        self.assertEqual((result.model, result.tokens_in, result.tokens_out), ("vendor/model-a:free", 20, 4))
        self.assertTrue(post.call_args.kwargs["stream"])

    def test_a_mid_stream_error_keeps_the_partial_text(self):
        error_event = "data: " + json.dumps({"error": {"code": 502, "message": "provider died"}})
        response = sse("Partial ", "answer", usage=None, extra=[error_event])
        produced = []
        with mock.patch("apps.ai_engine.openrouter.requests.post", return_value=response):
            with self.assertRaises(OpenRouterError) as ctx:
                for piece in OpenRouterProvider().stream([{"role": "user", "content": "Hi"}]):
                    produced.append(piece)
        self.assertEqual(ctx.exception.partial_text, "Partial answer")
        self.assertEqual(produced, ["Partial ", "answer"])

    def test_a_dropped_connection_mid_stream_is_an_error_with_partial_text(self):
        response = sse("One ", "two ", "three", usage=None)
        response._break_after = 5
        with mock.patch("apps.ai_engine.openrouter.requests.post", return_value=response):
            with self.assertRaises(OpenRouterError) as ctx:
                list(OpenRouterProvider().stream([{"role": "user", "content": "Hi"}]))
        self.assertEqual(ctx.exception.partial_text, "One two ")

    def test_an_empty_answer_is_asked_again_without_the_model_that_served_it(self):
        empty = FakeResponse(200, {"model": "vendor/model-a:free", "choices": [{"message": {"content": ""}}]})
        with mock.patch("apps.ai_engine.openrouter.requests.post", side_effect=[empty, ok(model="openrouter/free")]) as post:
            result = OpenRouterProvider().complete([{"role": "user", "content": "Hi"}])
        self.assertEqual((result.text, result.model), ("Hello", "openrouter/free"))
        second = post.call_args_list[1].kwargs["json"]
        self.assertEqual(second["model"], "openrouter/free")
        self.assertNotIn("vendor/model-a:free", second.get("models", []))

    def test_an_empty_stream_is_asked_again_once_then_fails(self):
        empty = FakeResponse(200, lines=["data: " + json.dumps({"model": "vendor/model-a:free", "choices": [{"delta": {}, "finish_reason": "stop"}]}), "data: [DONE]"])
        result = openrouter.StreamResult()
        with mock.patch("apps.ai_engine.openrouter.requests.post", side_effect=[empty, sse("Hi", model="openrouter/free")]) as post:
            pieces = list(OpenRouterProvider().stream([{"role": "user", "content": "Hi"}], result=result))
        self.assertEqual((pieces, result.model, post.call_count), (["Hi"], "openrouter/free", 2))

        again = FakeResponse(200, lines=list(empty._lines))
        with mock.patch("apps.ai_engine.openrouter.requests.post", side_effect=[again, FakeResponse(200, lines=list(empty._lines))]) as post:
            with self.assertRaises(OpenRouterError):
                list(OpenRouterProvider().stream([{"role": "user", "content": "Hi"}]))
        self.assertEqual(post.call_count, 2)


@override_settings(**OR_SETTINGS)
class ProviderChainTests(SimpleTestCase):
    def setUp(self):
        cache.clear()
        openrouter.breaker.reset()
        sleep = mock.patch("apps.ai_engine.openrouter.time.sleep")
        sleep.start()
        self.addCleanup(sleep.stop)

    def test_provider_resolution(self):
        self.assertEqual(configured_provider(""), "openrouter")
        with override_settings(AI_PROVIDER="local"):
            self.assertEqual(configured_provider(""), "local")
        with override_settings(AI_PROVIDER="gemini"):
            self.assertEqual(configured_provider("g-key"), "gemini")
        with override_settings(OPENROUTER_API_KEY=""):
            self.assertEqual(configured_provider("g-key"), "gemini")
            self.assertEqual(configured_provider(""), "local")
        with override_settings(OPENROUTER_API_KEY="", AI_FALLBACK_ENABLED=False):
            # Legacy: no provider at all still means "gemini", which fails loudly.
            self.assertEqual(configured_provider(""), "gemini")

    def test_generate_uses_openrouter_and_records_the_served_model(self):
        client = GeminiClient(api_key="")
        self.assertFalse(client.use_fallback)
        self.assertEqual(client.active_model, "vendor/model-a:free")
        with mock.patch("apps.ai_engine.openrouter.requests.post", return_value=ok("Answer", model="other/served:free")):
            with ai_usage.track_ai_usage() as collector:
                text, tokens_in, tokens_out = client.generate_with_usage("Q?", system_instruction="S")
        self.assertEqual((text, tokens_in, tokens_out), ("Answer", 12, 5))
        self.assertEqual(client.active_model, "other/served:free")
        [call] = collector.calls
        self.assertEqual((call.model, call.tokens_in, call.tokens_out, call.estimated), ("other/served:free", 12, 5, False))
        self.assertEqual(call.cost_usd, 0)

    def test_failure_falls_back_to_local_and_opens_the_breaker(self):
        client = GeminiClient(api_key="")
        prompt = "STUDENT QUESTION: what?"
        with mock.patch("apps.ai_engine.openrouter.requests.post", return_value=FakeResponse(503, {})) as post:
            for _ in range(3):
                client = GeminiClient(api_key="")
                client.generate(prompt)
                self.assertEqual(client.active_model, FALLBACK_MODEL_NAME)
                self.assertTrue(client.use_fallback)
            calls_before = post.call_count
            self.assertTrue(openrouter.breaker.is_open())
            skipped = GeminiClient(api_key="")
            self.assertEqual(skipped.provider, "local")
            self.assertEqual(skipped.active_model, FALLBACK_MODEL_NAME)
            skipped.generate(prompt)
        self.assertEqual(post.call_count, calls_before)

    def test_failure_falls_back_to_gemini_when_it_has_a_key(self):
        client = GeminiClient(api_key="g-key", text_model="gemini-2.0-flash")
        with mock.patch("apps.ai_engine.openrouter.requests.post", return_value=FakeResponse(400, {})), \
             mock.patch.object(GeminiClient, "_gemini_generate_with_usage", return_value=("from gemini", 3, 4)) as gem:
            self.assertEqual(client.generate("Q"), "from gemini")
        gem.assert_called_once()
        self.assertEqual(client.active_model, "gemini-2.0-flash")

    def test_no_fallback_when_disabled_raises(self):
        with override_settings(AI_FALLBACK_ENABLED=False):
            client = GeminiClient(api_key="")
            with mock.patch("apps.ai_engine.openrouter.requests.post", return_value=FakeResponse(400, {})):
                with self.assertRaises(OpenRouterError):
                    client.generate("Q")

    def test_stream_through_openrouter(self):
        client = GeminiClient(api_key="")
        with mock.patch("apps.ai_engine.openrouter.requests.post", return_value=sse("A ", "B")):
            with ai_usage.track_ai_usage() as collector:
                self.assertEqual("".join(client.generate_stream("Q")), "A B")
        self.assertEqual(collector.calls[0].model, "vendor/model-a:free")
        self.assertEqual((collector.calls[0].tokens_in, collector.calls[0].tokens_out), (20, 4))
        self.assertFalse(client.last_stream_truncated)

    def test_stream_failure_before_the_first_token_falls_back(self):
        client = GeminiClient(api_key="")
        prompt = "[1] Source: Notes · Page 2\n> Chlorophyll absorbs light.\n\nSTUDENT QUESTION: chlorophyll light?"
        with mock.patch("apps.ai_engine.openrouter.requests.post", return_value=FakeResponse(503, {})):
            text = "".join(client.generate_stream(prompt))
        self.assertIn("[Local fallback mode]", text)
        self.assertEqual(client.active_model, FALLBACK_MODEL_NAME)

    def test_stream_failure_after_tokens_keeps_the_partial_answer(self):
        client = GeminiClient(api_key="")
        response = sse("Kept ", "part", usage=None, extra=["data: " + json.dumps({"error": {"message": "x"}})])
        with mock.patch("apps.ai_engine.openrouter.requests.post", return_value=response):
            with ai_usage.track_ai_usage() as collector:
                text = "".join(client.generate_stream("Q"))
        self.assertEqual(text, "Kept part")
        self.assertTrue(client.last_stream_truncated)
        self.assertEqual(client.active_model, "vendor/model-a:free")
        self.assertEqual(len(collector.calls), 1)

    def test_structured_output_is_extracted_validated_and_repaired_once(self):
        good = {"sections": [{"heading": "H", "summary": "S", "key_points": ["p"]}]}
        responses = [ok("Sure! Here it is: {\"sections\": 5} thanks"), ok("```json\n" + json.dumps(good) + "\n```")]
        client = GeminiClient(api_key="")
        with mock.patch("apps.ai_engine.openrouter.requests.post", side_effect=responses) as post:
            result = client.generate_structured("Summarise", pydantic_model=SummaryOutput)
        self.assertIsInstance(result, SummaryOutput)
        self.assertEqual(result.sections[0].heading, "H")
        self.assertEqual(post.call_count, 2)
        self.assertIn("IMPORTANT", post.call_args.kwargs["json"]["messages"][-1]["content"])

    def test_structured_output_falls_back_after_the_repair_fails(self):
        client = GeminiClient(api_key="")
        prompt = "[1] Source: Notes · Page 1\n> Photosynthesis makes glucose. It needs light.\n\nTask: summary"
        with mock.patch("apps.ai_engine.openrouter.requests.post", return_value=ok("no json here")) as post:
            result = client.generate_structured(prompt, pydantic_model=SummaryOutput)
        self.assertEqual(post.call_count, 2)
        self.assertIsInstance(result, SummaryOutput)
        self.assertEqual(client.active_model, FALLBACK_MODEL_NAME)

    def test_extract_first_json(self):
        self.assertEqual(extract_first_json('noise {"a": {"b": "}"}} {"c": 1}'), {"a": {"b": "}"}})
        self.assertEqual(extract_first_json("[1, 2] tail"), [1, 2])
        with self.assertRaises(ValueError):
            extract_first_json("nothing")

    def test_embeddings_stay_local_without_a_gemini_key(self):
        with override_settings(AI_FALLBACK_ENABLED=False):
            client = GeminiClient(api_key="")
            self.assertTrue(client.embeddings_use_fallback)
            self.assertEqual(len(client.embed_query("photosynthesis")), len(client.embed(["x"])[0]))
        self.assertFalse(GeminiClient(api_key="g-key").embeddings_use_fallback)

    def test_provider_status(self):
        status = provider_status()
        self.assertEqual(status["provider"], "openrouter")
        self.assertEqual(status["label"], "model-a (free)")
        self.assertFalse(status["offline"])
        with override_settings(OPENROUTER_API_KEY=""):
            self.assertTrue(provider_status()["offline"])


class FreeModelPriceTests(SimpleTestCase):
    def test_any_free_model_costs_nothing_without_a_warning(self):
        with self.assertNoLogs("studymate.ai.usage", level="WARNING"):
            self.assertEqual(ai_usage.compute_cost("someone/new-model:free", 1000, 1000), 0)


class HealthProviderTests(TestCase):
    def test_health_reports_openrouter(self):
        with override_settings(**OR_SETTINGS):
            payload = self.client.get(reverse("health")).json()
        self.assertEqual(payload["ai_provider"], "openrouter")


def daily_limited(reset_in_s=3 * 3600, in_body=False):
    """OpenRouter's answer once the free-model daily quota is used up."""
    import time as _t
    limit_headers = {
        "X-RateLimit-Limit": "50",
        "X-RateLimit-Remaining": "0",
        "X-RateLimit-Reset": str(int((_t.time() + reset_in_s) * 1000)),
    }
    error = {"code": 429, "message": "Rate limit exceeded: free-models-per-day. Add 10 credits to unlock 1000 free model requests per day"}
    if in_body:
        error["metadata"] = {"headers": limit_headers}
        return FakeResponse(429, {"error": error})
    return FakeResponse(429, {"error": error}, headers=limit_headers)


@override_settings(**OR_SETTINGS)
class DailyQuotaTests(SimpleTestCase):
    """The free tier's daily request cap is not a momentary rate limit: retrying
    only adds seconds to every question until it resets."""

    def setUp(self):
        cache.clear()
        openrouter.breaker.reset()
        sleep = mock.patch("apps.ai_engine.openrouter.time.sleep")
        self.sleep = sleep.start()
        self.addCleanup(sleep.stop)

    def test_the_daily_cap_is_not_retried_and_reports_its_reset_time(self):
        import time as _t
        for in_body in (False, True):
            with self.subTest(in_body=in_body):
                with mock.patch("apps.ai_engine.openrouter.requests.post", return_value=daily_limited(in_body=in_body)) as post:
                    with self.assertRaises(OpenRouterError) as ctx:
                        OpenRouterProvider().complete([{"role": "user", "content": "Hi"}])
                self.assertEqual(post.call_count, 1)
                self.sleep.assert_not_called()
                self.assertFalse(ctx.exception.retryable)
                self.assertAlmostEqual(ctx.exception.blocked_until, _t.time() + 3 * 3600, delta=60)

    def test_a_short_window_reset_is_still_retried(self):
        limited = daily_limited(reset_in_s=1)
        with mock.patch("apps.ai_engine.openrouter.requests.post", side_effect=[limited, ok()]) as post:
            result = OpenRouterProvider().complete([{"role": "user", "content": "Hi"}])
        self.assertEqual((result.text, post.call_count), ("Hello", 2))

    def test_the_client_skips_openrouter_until_the_quota_resets(self):
        import time as _t
        prompt = "STUDENT QUESTION: what?"
        with mock.patch("apps.ai_engine.openrouter.requests.post", return_value=daily_limited()) as post:
            client = GeminiClient(api_key="")
            client.generate(prompt)
            self.assertTrue(client.use_fallback)
            # One answer is enough: the breaker opens until the reset time,
            # not for the short cooldown after three failures.
            self.assertTrue(openrouter.breaker.is_open())
            self.assertAlmostEqual(cache.get(openrouter.CircuitBreaker.OPEN_KEY), _t.time() + 3 * 3600, delta=60)
            GeminiClient(api_key="").generate(prompt)
            self.assertEqual(post.call_count, 1)
        self.assertEqual(provider_status()["quota_reset_at"] is not None, True)

    def test_streaming_also_opens_the_breaker_until_the_reset(self):
        with mock.patch("apps.ai_engine.openrouter.requests.post", return_value=daily_limited()):
            text = "".join(GeminiClient(api_key="").generate_stream("STUDENT QUESTION: what?"))
        self.assertTrue(text)
        self.assertTrue(openrouter.breaker.is_open())
