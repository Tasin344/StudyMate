"""Gemini provider settings: which embedder is used, and the outbound proxy.

No test talks to the network.
"""

from __future__ import annotations

from types import SimpleNamespace
from unittest import mock

from django.conf import settings
from django.test import SimpleTestCase, override_settings

from apps.ai_engine.gemini_client import GeminiClient


@override_settings(OPENROUTER_API_KEY="", AI_PROVIDER="auto", AI_FALLBACK_ENABLED=True)
class EmbeddingsProviderTests(SimpleTestCase):
    """The vector index is built with one embedder; a newly configured Gemini
    key must not silently switch the embedder (the stored vectors would no
    longer match the queries)."""

    def test_auto_uses_gemini_embeddings_when_a_gemini_key_is_set(self):
        with override_settings(AI_EMBEDDINGS="auto"):
            self.assertFalse(GeminiClient(api_key="g-key").embeddings_use_fallback)

    def test_local_keeps_the_local_embedder_even_with_a_gemini_key(self):
        with override_settings(AI_EMBEDDINGS="local"):
            client = GeminiClient(api_key="g-key")
            self.assertTrue(client.embeddings_use_fallback)
            self.assertFalse(client.use_fallback)  # text still comes from Gemini
            vectors = client.embed(["Chlorophyll absorbs light."])
        self.assertEqual(len(vectors), 1)

    def test_gemini_without_a_key_falls_back_to_local(self):
        with override_settings(AI_EMBEDDINGS="gemini"):
            self.assertTrue(GeminiClient(api_key="").embeddings_use_fallback)
            self.assertFalse(GeminiClient(api_key="g-key").embeddings_use_fallback)


class GeminiProxyTests(SimpleTestCase):
    def setUp(self):
        GeminiClient._client = None
        self.addCleanup(setattr, GeminiClient, "_client", None)

    def _client_kwargs(self):
        with mock.patch("google.genai.Client") as factory:
            GeminiClient._get_client()
        return factory.call_args.kwargs

    @override_settings(GEMINI_API_KEY="g-key", AI_HTTP_PROXY="socks5h://127.0.0.1:9050")
    def test_the_sdk_client_uses_the_configured_proxy(self):
        kwargs = self._client_kwargs()
        options = kwargs["http_options"]
        self.assertEqual(options.client_args["proxy"], "socks5h://127.0.0.1:9050")
        self.assertEqual(options.async_client_args["proxy"], "socks5h://127.0.0.1:9050")

    @override_settings(GEMINI_API_KEY="g-key", AI_HTTP_PROXY="")
    def test_no_proxy_means_a_direct_connection(self):
        options = self._client_kwargs().get("http_options")
        self.assertFalse(getattr(options, "client_args", None))


class HermeticTestSettingsTests(SimpleTestCase):
    def test_tests_never_see_the_real_ai_keys_from_dotenv(self):
        # .env holds the developer's real keys; a test that reached a real
        # provider would be slow, flaky and spend the free quota.
        self.assertEqual(settings.GEMINI_API_KEY, "")
        self.assertEqual(settings.OPENROUTER_API_KEY, "")
        # ...and no outbound route: a test that forgot a mock fails fast
        # instead of reaching a provider through the developer's proxy.
        self.assertEqual(settings.AI_HTTP_PROXY, "")
        self.assertEqual(settings.AI_EMBEDDINGS, "auto")


@override_settings(OPENROUTER_API_KEY="", AI_PROVIDER="auto", AI_FALLBACK_ENABLED=True, AI_EMBEDDINGS="local")
class GeminiFallbackTests(SimpleTestCase):
    """A Gemini outage, quota or network block must not reach the student as an
    error: the answer falls back to the local provider, as with OpenRouter."""

    def test_a_failed_gemini_call_falls_back_to_local(self):
        from apps.ai_engine.exceptions import GeminiError

        client = GeminiClient(api_key="g-key")
        with mock.patch.object(GeminiClient, "_gemini_generate_with_usage", side_effect=GeminiError("403 Forbidden")):
            text = client.generate("STUDENT QUESTION: what is chlorophyll?")
        self.assertTrue(text)
        self.assertTrue(client.use_fallback)

    def test_a_failed_gemini_stream_falls_back_to_local(self):
        from apps.ai_engine.exceptions import GeminiError

        def broken(*args, **kwargs):
            raise GeminiError("503 high demand")
            yield  # pragma: no cover

        client = GeminiClient(api_key="g-key")
        with mock.patch.object(GeminiClient, "_gemini_stream", side_effect=broken), \
                mock.patch("apps.ai_engine.gemini_client.time.sleep"):
            text = "".join(client.generate_stream("STUDENT QUESTION: what is chlorophyll?"))
        self.assertTrue(text)
        self.assertTrue(client.use_fallback)

    @override_settings(AI_FALLBACK_ENABLED=False)
    def test_without_the_fallback_the_error_is_raised(self):
        from apps.ai_engine.exceptions import AIEngineError, GeminiError

        with mock.patch.object(GeminiClient, "_gemini_generate_with_usage", side_effect=GeminiError("down")):
            with self.assertRaises(AIEngineError):
                GeminiClient(api_key="g-key").generate("Q?")


GOOGLE_BLOCK_PAGE = (
    "403 Forbidden. {'message': '<!DOCTYPE html><title>Error 403 (Forbidden)!!1</title>"
    "<p>Your client does not have permission to get URL', 'status': 'Forbidden'}"
)


@override_settings(GEMINI_API_KEY="g-key", AI_HTTP_PROXY="socks5h://127.0.0.1:9050", AI_PROXY_ROTATE_ON_BLOCK=True,
                   OPENROUTER_API_KEY="", AI_PROVIDER="auto", AI_FALLBACK_ENABLED=True, AI_EMBEDDINGS="local")
class ProxyCircuitRotationTests(SimpleTestCase):
    """Google answers most Tor exit nodes with an HTML 403 page; with a SOCKS
    proxy the client asks Tor for another circuit (new SOCKS credentials)."""

    def setUp(self):
        GeminiClient._client = None
        self.addCleanup(setattr, GeminiClient, "_client", None)
        sleep = mock.patch("apps.ai_engine.gemini_client.time.sleep")
        sleep.start()
        self.addCleanup(sleep.stop)

    def _sdk(self, outcomes):
        """A fake genai.Client factory; each client fails or answers per ``outcomes``."""
        proxies, queue = [], list(outcomes)

        def factory(**kwargs):
            options = kwargs.get("http_options")
            proxies.append(options.client_args["proxy"] if options else None)
            outcome = queue.pop(0)
            client = mock.Mock()
            if isinstance(outcome, Exception):
                client.models.generate_content.side_effect = outcome
            else:
                response = mock.Mock(text=outcome, usage_metadata=None, candidates=[])
                client.models.generate_content.return_value = response
            return client

        return factory, proxies

    def test_a_blocked_exit_is_retried_on_a_new_circuit(self):
        factory, proxies = self._sdk([Exception(GOOGLE_BLOCK_PAGE), Exception(GOOGLE_BLOCK_PAGE), "Chlorophyll absorbs light."])
        with mock.patch("google.genai.Client", side_effect=factory), \
                mock.patch.object(GeminiClient, "_extract_text", side_effect=lambda r: r.text), \
                mock.patch.object(GeminiClient, "_note_response", return_value=(1, 1)):
            client = GeminiClient(api_key="g-key")
            text = client.generate("Q?")
        self.assertEqual(text, "Chlorophyll absorbs light.")
        self.assertFalse(client.use_fallback)
        self.assertEqual(len(proxies), 3)
        self.assertEqual(len(set(proxies)), 3)  # three different circuits
        self.assertTrue(all(p.startswith("socks5h://") and p.endswith("@127.0.0.1:9050") for p in proxies[1:]))

    @override_settings(AI_PROXY_MAX_ROTATIONS=8)
    def test_an_exit_in_an_unsupported_country_is_retried_on_a_new_circuit(self):
        # Gemini answers requests from some countries with this 400; through
        # Tor it depends on the exit node, so another circuit usually works.
        location = Exception("400 FAILED_PRECONDITION. {'error': {'code': 400, 'message': "
                             "'User location is not supported for the API use.', 'status': 'FAILED_PRECONDITION'}}")
        factory, proxies = self._sdk([location, "Chlorophyll absorbs light."])
        with mock.patch("google.genai.Client", side_effect=factory), \
                mock.patch.object(GeminiClient, "_extract_text", side_effect=lambda r: r.text), \
                mock.patch.object(GeminiClient, "_note_response", return_value=(1, 1)):
            client = GeminiClient(api_key="g-key")
            text = client.generate("Q?")
        self.assertEqual(text, "Chlorophyll absorbs light.")
        self.assertEqual(len(set(proxies)), 2)

    def test_a_dropped_connection_moves_to_a_new_circuit(self):
        # A Tor circuit that cut a response off tends to cut the next one off
        # at the same byte; retrying on it used up every attempt.
        drop = Exception("peer closed connection without sending complete message body "
                         "(received 1116 bytes, expected 1633)")
        factory, proxies = self._sdk([drop, "Chlorophyll absorbs light."])
        with mock.patch("google.genai.Client", side_effect=factory), \
                mock.patch.object(GeminiClient, "_extract_text", side_effect=lambda r: r.text), \
                mock.patch.object(GeminiClient, "_note_response", return_value=(1, 1)):
            client = GeminiClient(api_key="g-key")
            text = client.generate("Q?")
        self.assertEqual(text, "Chlorophyll absorbs light.")
        self.assertEqual(len(set(proxies)), 2)

    def test_rotations_do_not_use_up_the_retry_attempts(self):
        outcomes = [Exception(GOOGLE_BLOCK_PAGE)] * 6 + ["Chlorophyll absorbs light."]
        factory, proxies = self._sdk(outcomes)
        with mock.patch("google.genai.Client", side_effect=factory), \
                mock.patch.object(GeminiClient, "_extract_text", side_effect=lambda r: r.text), \
                mock.patch.object(GeminiClient, "_note_response", return_value=(1, 1)):
            client = GeminiClient(api_key="g-key")
            self.assertEqual(client.generate("Q?"), "Chlorophyll absorbs light.")
        self.assertEqual(len(proxies), 7)

    def test_cut_off_responses_rotate_without_using_up_the_attempts(self):
        # Through Tor, "peer closed connection (received 1116 bytes, expected
        # 1633)" is Google's 403 page cut short: a blocked exit, not noise.
        # Five in a row used up the four attempts and the student got the
        # offline tutor although the sixth circuit worked.
        drop = Exception("peer closed connection without sending complete message body "
                         "(received 1116 bytes, expected 1633)")
        factory, proxies = self._sdk([drop] * 5 + ["Chlorophyll absorbs light."])
        with mock.patch("google.genai.Client", side_effect=factory), \
                mock.patch.object(GeminiClient, "_extract_text", side_effect=lambda r: r.text), \
                mock.patch.object(GeminiClient, "_note_response", return_value=(1, 1)):
            client = GeminiClient(api_key="g-key")
            self.assertEqual(client.generate("Q?"), "Chlorophyll absorbs light.")
        self.assertFalse(client.use_fallback)
        self.assertEqual(len(set(proxies)), 6)

    @override_settings(AI_PROXY_MAX_ROTATIONS=2)
    def test_cut_off_responses_stop_when_the_rotations_run_out(self):
        drop = Exception("peer closed connection without sending complete message body")
        factory, proxies = self._sdk([drop] * 10)
        with mock.patch("google.genai.Client", side_effect=factory):
            client = GeminiClient(api_key="g-key")
            client.generate("STUDENT QUESTION: what?")
        self.assertTrue(client.use_fallback)
        self.assertLessEqual(len(proxies), 2 + 4)  # two new circuits, then the normal four attempts

    @override_settings(AI_PROXY_ROTATE_ON_BLOCK=False)
    def test_without_rotation_a_block_falls_back_at_once(self):
        factory, proxies = self._sdk([Exception(GOOGLE_BLOCK_PAGE)])
        with mock.patch("google.genai.Client", side_effect=factory):
            client = GeminiClient(api_key="g-key")
            client.generate("STUDENT QUESTION: what?")
        self.assertEqual(len(proxies), 1)
        self.assertTrue(client.use_fallback)


@override_settings(GEMINI_API_KEY="g-key", AI_HTTP_PROXY="socks5h://127.0.0.1:9050", AI_PROXY_ROTATE_ON_BLOCK=True,
                   OPENROUTER_API_KEY="", AI_PROVIDER="auto", AI_FALLBACK_ENABLED=True, AI_EMBEDDINGS="local")
class GeminiStreamResilienceTests(SimpleTestCase):
    """The tutor streams its answers. The SDK raises its own errors (not
    AIEngineError) while the stream is iterated - that is when the HTTP
    request goes out - so a blocked Tor exit must get the same new circuit
    as a non-streamed call, and any other failure before the first token must
    fall back instead of reaching the student as Google's HTML error page."""

    def setUp(self):
        GeminiClient._client = None
        self.addCleanup(setattr, GeminiClient, "_client", None)
        for target in ("apps.ai_engine.gemini_client.time.sleep",):
            patcher = mock.patch(target)
            patcher.start()
            self.addCleanup(patcher.stop)
        patcher = mock.patch.object(GeminiClient, "_note_response", return_value=(1, 1))
        patcher.start()
        self.addCleanup(patcher.stop)

    @staticmethod
    def _stream(outcome):
        """Like the SDK: nothing happens until the first iteration."""
        texts, error = (outcome, None) if isinstance(outcome, list) else ([], outcome)
        if isinstance(outcome, tuple):
            texts, error = outcome
        for text in texts:
            yield SimpleNamespace(text=text, usage_metadata=None, candidates=[])
        if error is not None:
            raise error

    def _sdk(self, outcomes):
        proxies, queue = [], list(outcomes)

        def factory(**kwargs):
            options = kwargs.get("http_options")
            proxies.append(options.client_args["proxy"] if options else None)
            outcome = queue.pop(0)
            client = mock.Mock()
            client.models.generate_content_stream.side_effect = lambda **kw: self._stream(outcome)
            return client

        return factory, proxies

    def test_a_blocked_exit_is_retried_on_a_new_circuit(self):
        factory, proxies = self._sdk([Exception(GOOGLE_BLOCK_PAGE), Exception(GOOGLE_BLOCK_PAGE),
                                      ["Chlorophyll ", "absorbs light."]])
        with mock.patch("google.genai.Client", side_effect=factory):
            client = GeminiClient(api_key="g-key")
            text = "".join(client.generate_stream("Q?"))
        self.assertEqual(text, "Chlorophyll absorbs light.")
        self.assertFalse(client.use_fallback)
        self.assertEqual(len(set(proxies)), 3)

    def test_an_sdk_error_before_the_first_token_falls_back(self):
        # A plain SDK exception (as google.genai.errors.ClientError is), not a GeminiError.
        factory, _ = self._sdk([Exception("400 INVALID_ARGUMENT: request contains an invalid argument")])
        with mock.patch("google.genai.Client", side_effect=factory):
            client = GeminiClient(api_key="g-key")
            text = "".join(client.generate_stream("STUDENT QUESTION: what is chlorophyll?"))
        self.assertTrue(text)
        self.assertTrue(client.use_fallback)

    @override_settings(AI_FALLBACK_ENABLED=False)
    def test_without_the_fallback_the_error_is_an_ai_engine_error(self):
        from apps.ai_engine.exceptions import AIEngineError

        factory, _ = self._sdk([Exception("400 INVALID_ARGUMENT: request contains an invalid argument")])
        with mock.patch("google.genai.Client", side_effect=factory):
            with self.assertRaises(AIEngineError):
                "".join(GeminiClient(api_key="g-key").generate_stream("Q?"))

    def test_a_stream_that_breaks_off_keeps_its_text(self):
        drop = Exception("peer closed connection without sending complete message body")
        factory, _ = self._sdk([(["Chlorophyll ", "absorbs "], drop)])
        with mock.patch("google.genai.Client", side_effect=factory):
            client = GeminiClient(api_key="g-key")
            text = "".join(client.generate_stream("Q?"))
        self.assertEqual(text, "Chlorophyll absorbs ")
        self.assertTrue(client.last_stream_truncated)
        self.assertFalse(client.use_fallback)


@override_settings(GEMINI_API_KEY="g-key", OPENROUTER_API_KEY="", AI_PROVIDER="auto", AI_FALLBACK_ENABLED=True,
                   AI_EMBEDDINGS="local", AI_HTTP_PROXY="", GEMINI_CALL_DEADLINE=30, GEMINI_REQUEST_TIMEOUT=20)
class DeadlineTests(SimpleTestCase):
    """A student never waits minutes for a model: past the deadline the call
    gives up and the answer comes from the local provider."""

    def setUp(self):
        GeminiClient._client = None
        self.addCleanup(setattr, GeminiClient, "_client", None)

    def test_retries_stop_at_the_deadline_and_fall_back(self):
        clock = {"now": 1000.0}

        def slow_failure():
            clock["now"] += 25  # every attempt takes 25 s and fails transiently
            raise Exception("503 UNAVAILABLE: high demand")

        client = GeminiClient(api_key="g-key")
        with mock.patch("apps.ai_engine.gemini_client.time.monotonic", side_effect=lambda: clock["now"]), \
                mock.patch("apps.ai_engine.gemini_client.time.sleep"):
            calls = mock.Mock(side_effect=slow_failure)
            from apps.ai_engine.exceptions import GeminiError
            with self.assertRaises(GeminiError):
                client._call_with_retries(calls, description="Gemini text generation")
        self.assertEqual(calls.call_count, 2)  # 25 s, 50 s > 30 s deadline: no third attempt

    def test_each_request_has_a_timeout(self):
        with mock.patch("google.genai.Client") as factory:
            GeminiClient._get_client()
        self.assertEqual(factory.call_args.kwargs["http_options"].timeout, 20_000)


class TransientNetworkErrorTests(SimpleTestCase):
    """Dropped connections are network noise (common through a proxy), not a
    verdict on the request: they are retried."""

    def test_dropped_connections_are_retryable(self):
        for message in (
            "peer closed connection without sending complete message body (received 1116 bytes, expected 1633)",
            "Server disconnected without sending a response.",
            "[Errno 104] Connection reset by peer",
            "RemoteProtocolError: incomplete chunked read",
        ):
            with self.subTest(message=message):
                self.assertTrue(GeminiClient._is_retryable(Exception(message)))

    def test_content_rejections_stay_final(self):
        self.assertFalse(GeminiClient._is_retryable(Exception("400 INVALID_ARGUMENT: request contains an invalid argument")))
