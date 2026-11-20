"""Outbound requests to Google services (YouTube search, transcripts) through
``AI_HTTP_PROXY``: a new Tor circuit per refusal, and the direct connection
when circuit after circuit is refused (apps/core/outbound.py).

Seen live: Google refused every Tor exit while the machine's own connection
worked; each new video topic took 15-20 s of circuit changes, and a
transcript import failed outright.
"""

from __future__ import annotations

from unittest import mock

from django.test import SimpleTestCase, override_settings

from apps.core.outbound import ProxyCircuit

TOR = "socks5h://127.0.0.1:9050"


@override_settings(AI_HTTP_PROXY=TOR, AI_PROXY_DIRECT_AFTER=3, AI_PROXY_DIRECT_MINUTES=30)
class ProxyCircuitDirectFallbackTests(SimpleTestCase):
    def setUp(self):
        self.clock = {"now": 1000.0}
        patcher = mock.patch("apps.core.outbound.time.monotonic", side_effect=lambda: self.clock["now"])
        patcher.start()
        self.addCleanup(patcher.stop)
        self.circuit = ProxyCircuit("test")

    def test_each_refusal_gets_a_new_circuit(self):
        seen = [self.circuit.url()]
        for _ in range(2):
            self.circuit.rotate()
            seen.append(self.circuit.url())
        self.assertEqual(len(set(seen)), 3)
        self.assertTrue(all(url.startswith("socks5h://") for url in seen))

    def test_after_a_few_refused_circuits_the_direct_connection_is_used(self):
        for _ in range(3):
            self.circuit.rotate()
        self.assertIsNone(self.circuit.proxies())
        self.assertEqual(self.circuit.url(), "")
        self.assertTrue(self.circuit.bypassing())

    def test_the_direct_connection_is_kept_for_a_while(self):
        for _ in range(3):
            self.circuit.rotate()
        self.clock["now"] += 29 * 60
        self.assertIsNone(self.circuit.proxies())
        self.clock["now"] += 2 * 60
        self.assertTrue(self.circuit.proxies()["https"].startswith("socks5h://"))

    def test_a_failure_on_the_direct_path_goes_back_to_the_proxy(self):
        # A machine whose only way out is Tor: the direct request fails.
        for _ in range(3):
            self.circuit.rotate()
        self.circuit.rotate()
        self.assertFalse(self.circuit.bypassing())
        self.assertTrue(self.circuit.proxies()["https"].startswith("socks5h://"))
        # ...and needs three refusals in a row again before trying direct.
        self.circuit.rotate()
        self.circuit.rotate()
        self.assertFalse(self.circuit.bypassing())

    def test_refusals_far_apart_do_not_add_up(self):
        self.circuit.rotate()
        self.circuit.rotate()
        self.clock["now"] += 5 * 60
        self.circuit.rotate()
        self.assertFalse(self.circuit.bypassing())

    @override_settings(AI_PROXY_DIRECT_MINUTES=0)
    def test_the_direct_fallback_can_be_switched_off(self):
        for _ in range(10):
            self.circuit.rotate()
        self.assertTrue(self.circuit.proxies()["https"].startswith("socks5h://"))

    @override_settings(AI_HTTP_PROXY="")
    def test_without_a_proxy_nothing_changes(self):
        for _ in range(5):
            self.circuit.rotate()
        self.assertIsNone(self.circuit.proxies())
        self.assertFalse(self.circuit.bypassing())
