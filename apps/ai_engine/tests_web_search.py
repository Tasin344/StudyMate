"""Web search for the tutor: spotting an explicit "search the web ..." request,
and the search itself (apps/ai_engine/web_search.py).

No test talks to the network: the ddgs library is replaced by a fake.
"""

from __future__ import annotations

from unittest import mock

from django.core.cache import cache
from django.test import SimpleTestCase, override_settings

from apps.ai_engine import web_search
from apps.ai_engine.intents import web_search_query

# --------------------------------------------------------------------------
# "search the web and tell me ..." -> the query to search for
# --------------------------------------------------------------------------

#: (message, words the extracted query must equal)
WEB_REQUESTS = [
    ("search the web and tell me who is the pm of bd right now?", "who is the pm of bd right now"),
    ("Search the internet: what is the population of Dhaka", "what is the population of Dhaka"),
    ("can you look it up online who won the 2026 FIFA World Cup", "who won the 2026 FIFA World Cup"),
    ("please google it, latest version of Python", "latest version of Python"),
    ("do a web search for transformer architecture", "transformer architecture"),
    ("web search: Bangladesh GDP 2026", "Bangladesh GDP 2026"),
    ("who is the pm of bd right now? search the web", "who is the pm of bd right now"),
    ("tell me from the internet who is the president of the USA", "who is the president of the USA"),
    ("who is the current VC of BUET, search online please", "who is the current VC of BUET"),
    ("find out on the web when the next SSC exam starts", "when the next SSC exam starts"),
    ("google who is the pm of bd", "who is the pm of bd"),
    ("bangladesh er pm ke web e search kore bolo", "bangladesh er pm ke"),
    ("google kore bolo bangladesh er rajdhani ki", "bangladesh er rajdhani ki"),
    ("internet theke khuje bolo ajker dollar rate koto", "ajker dollar rate koto"),
    ("ইন্টারনেটে খুঁজে বলো বাংলাদেশের প্রধানমন্ত্রী কে", "বাংলাদেশের প্রধানমন্ত্রী কে"),
    ("বাংলাদেশের প্রধানমন্ত্রী কে, অনলাইনে সার্চ করে বলো", "বাংলাদেশের প্রধানমন্ত্রী কে"),
    ("ওয়েবে সার্চ করে জানাও আজকের আবহাওয়া কেমন", "আজকের আবহাওয়া কেমন"),
]

#: Messages that mention the web, search or Google but ask about them, or ask
#: about the material: normal tutor questions.
NOT_WEB_REQUESTS = [
    "How does a web search engine work?",
    "What is the internet?",
    "Explain how Google Search ranks pages",
    "search the document for LDA",
    "What is binary search?",
    "explain how to search the web effectively",
    "What is online learning in machine learning?",
    "Why is my internet slow when I search the web?",
    "Summarize the slides on web search",
    "google colab is not opening",
    "Google Scholar vs Semantic Scholar?",
    "Is it safe to google things during an exam?",
    "who is the pm of bd right now?",
    "internet ki?",
    "ওয়েব সার্চ ইঞ্জিন কিভাবে কাজ করে?",
    "ইন্টারনেট কী?",
    "",
]


class WebSearchRequestTests(SimpleTestCase):
    def test_explicit_requests_give_the_query_to_search_for(self):
        for message, query in WEB_REQUESTS:
            with self.subTest(message=message):
                self.assertEqual(web_search_query(message), query)

    def test_questions_about_the_web_are_not_requests(self):
        for message in NOT_WEB_REQUESTS:
            with self.subTest(message=message):
                self.assertEqual(web_search_query(message), "")

    def test_a_request_without_a_topic_is_not_a_request(self):
        # "search the web" alone names nothing to search for.
        self.assertEqual(web_search_query("search the web"), "")
        self.assertEqual(web_search_query("google it"), "")


# --------------------------------------------------------------------------
# search_web(): which engines, in which order, through which network path
# --------------------------------------------------------------------------

def _hit(title, body, url="https://en.wikipedia.org/wiki/Prime_Minister_of_Bangladesh"):
    return {"title": title, "body": body, "href": url}


class Flaky:
    """An engine whose answer changes from one request to the next (yahoo, live)."""

    def __init__(self, *outcomes):
        self.outcomes = list(outcomes)

    def next(self):
        return self.outcomes.pop(0) if len(self.outcomes) > 1 else self.outcomes[0]


PM_HITS = [
    _hit("Prime Minister of Bangladesh - Wikipedia",
         "Tarique Rahman is the current prime minister of Bangladesh, since 17 February 2026."),
    _hit("List of prime ministers of Bangladesh", "This article lists the prime ministers of Bangladesh.",
         "https://en.wikipedia.org/wiki/List_of_prime_ministers_of_Bangladesh"),
]


class FakeDDGS:
    """Stands in for ``ddgs.DDGS``: answers per backend (and proxy) from ``plan``.

    ``plan`` maps ``(backend, proxy)`` -> a list of hits or an exception; the
    calls are recorded in ``calls``.
    """

    calls: list = []
    plan: dict = {}

    def __init__(self, proxy=None, timeout=None, **kwargs):
        self.proxy = proxy

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def text(self, query, max_results=5, backend="auto", region="wt-wt", **kwargs):
        FakeDDGS.calls.append({"query": query, "backend": backend, "proxy": self.proxy, "region": region})
        outcome = FakeDDGS.plan.get((backend, self.proxy), Exception("No results found."))
        if isinstance(outcome, Flaky):
            outcome = outcome.next()
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


@override_settings(WEB_SEARCH_ENABLED=True, WEB_SEARCH_BACKENDS=["bing", "google", "yahoo"], WEB_SEARCH_REGION="wt-wt",
                   WEB_SEARCH_VIA_PROXY=True, AI_HTTP_PROXY="", WEB_SEARCH_CACHE_SECONDS=600, WEB_SEARCH_DEADLINE=20.0)
class SearchWebTests(SimpleTestCase):
    def setUp(self):
        cache.clear()
        FakeDDGS.calls = []
        FakeDDGS.plan = {}
        patcher = mock.patch("ddgs.DDGS", FakeDDGS)
        patcher.start()
        self.addCleanup(patcher.stop)
        # These tests are about the order of the attempts, whatever the engines are called.
        patcher = mock.patch.object(web_search, "_known_backends", return_value={"bing", "google", "yahoo"})
        patcher.start()
        self.addCleanup(patcher.stop)
        patcher = mock.patch("apps.ai_engine.web_search.time.sleep")
        self.sleep = patcher.start()
        self.addCleanup(patcher.stop)

    def test_a_flaky_engine_is_asked_once_more_after_a_pause(self):
        # Live QA run: yahoo said "No results found." to 40% of identical requests; the tutor
        # then told the student the web had nothing on "Who is the prime minister of Bangladesh?".
        FakeDDGS.plan = {("bing", None): Flaky(Exception("No results found."), PM_HITS)}
        results = web_search.search_web("who is the pm of bd right now")
        self.assertEqual(len(results), 2)
        self.assertEqual([c["backend"] for c in FakeDDGS.calls],
                         ["bing,google,yahoo", "bing", "google", "yahoo", "bing"])
        self.sleep.assert_called_once_with(web_search.RETRY_PAUSE_SECONDS)

    def test_wikipedia_finds_a_topic_by_its_title_when_the_engines_fail(self):
        FakeDDGS.plan = {("wikipedia", None): [_hit("Calvin cycle - Wikipedia", "The Calvin cycle is the light-"
                                                    "independent reactions of photosynthesis.",
                                                    "https://en.wikipedia.org/wiki/Calvin_cycle")]}
        with mock.patch.object(web_search, "_known_backends", return_value={"bing", "google", "yahoo", "wikipedia"}):
            results = web_search.search_web("Calvin cycle photosynthesis")
        self.assertEqual(results[0]["url"], "https://en.wikipedia.org/wiki/Calvin_cycle")
        self.assertEqual(FakeDDGS.calls[-1]["region"], "us-en")  # not "wt-wt": wt.wikipedia.org does not exist

    def test_engines_the_installed_ddgs_does_not_have_are_dropped(self):
        # ddgs 9.16 has no bing or google: asking for them silently ran "auto" (7-10 s).
        FakeDDGS.plan = {("yahoo", None): PM_HITS}
        with mock.patch.object(web_search, "_known_backends", return_value={"yahoo", "brave", "duckduckgo"}):
            results = web_search.search_web("who is the pm of bd right now")
        self.assertTrue(results)
        self.assertEqual([c["backend"] for c in FakeDDGS.calls], ["yahoo"])

    @override_settings(WEB_SEARCH_BACKENDS=["bing", "google"])
    def test_with_no_known_engine_configured_the_defaults_that_exist_are_used(self):
        FakeDDGS.plan = {("yahoo,duckduckgo", None): PM_HITS}
        with mock.patch.object(web_search, "_known_backends", return_value={"yahoo", "duckduckgo"}):
            self.assertTrue(web_search.search_web("who is the pm of bd right now"))
        self.assertEqual(FakeDDGS.calls[0]["backend"], "yahoo,duckduckgo")

    def test_the_engines_are_asked_together_first(self):
        FakeDDGS.plan = {("bing,google,yahoo", None): PM_HITS}
        results = web_search.search_web("who is the pm of bd right now")
        self.assertEqual([r["title"] for r in results], [h["title"] for h in PM_HITS])
        self.assertEqual(results[0]["url"], PM_HITS[0]["href"])
        self.assertIn("Tarique Rahman", results[0]["snippet"])
        self.assertEqual(results[0]["source"], "web")
        self.assertEqual(len(FakeDDGS.calls), 1)

    def test_when_the_engines_together_fail_each_is_tried_alone(self):
        # Seen live: DuckDuckGo (the library's default) and the combined call
        # returned nothing while Bing alone answered.
        FakeDDGS.plan = {("bing,google,yahoo", None): Exception("No results found."),
                         ("bing", None): Exception("DNSError"), ("google", None): PM_HITS}
        results = web_search.search_web("who is the pm of bd right now")
        self.assertEqual(len(results), 2)
        self.assertEqual([c["backend"] for c in FakeDDGS.calls], ["bing,google,yahoo", "bing", "google"])

    @override_settings(AI_HTTP_PROXY="socks5h://127.0.0.1:9050")
    def test_the_proxy_is_the_last_resort(self):
        # A machine without direct internet reaches the engines through Tor.
        FakeDDGS.plan = {("bing,google,yahoo", "socks5h://127.0.0.1:9050"): PM_HITS}
        results = web_search.search_web("who is the pm of bd right now")
        self.assertEqual(len(results), 2)
        self.assertEqual([c["proxy"] for c in FakeDDGS.calls][-1], "socks5h://127.0.0.1:9050")
        self.assertTrue(all(c["proxy"] is None for c in FakeDDGS.calls[:-1]))

    @override_settings(AI_HTTP_PROXY="socks5h://127.0.0.1:9050", WEB_SEARCH_VIA_PROXY=False)
    def test_the_proxy_can_be_left_out(self):
        web_search.search_web("who is the pm of bd right now")
        self.assertTrue(all(c["proxy"] is None for c in FakeDDGS.calls))

    def test_unrelated_results_are_dropped(self):
        # Through Tor an engine answered "latest python release" with YouTube TV help pages.
        junk = [_hit("Understanding the YouTube TV interface - Google Help", "This guide explains the YouTube TV interface.",
                     "https://support.google.com/youtubetv")]
        good = [_hit("Python Release Python 3.15.0", "The latest Python release is 3.15.0.", "https://www.python.org/downloads/")]
        FakeDDGS.plan = {("bing,google,yahoo", None): junk, ("bing", None): good}
        results = web_search.search_web("latest python release version")
        self.assertEqual([r["url"] for r in results], ["https://www.python.org/downloads/"])

    def test_a_bangla_query_searches_the_bangladesh_region(self):
        FakeDDGS.plan = {("bing,google,yahoo", None): PM_HITS}
        web_search.search_web("বাংলাদেশের প্রধানমন্ত্রী কে")
        self.assertEqual(FakeDDGS.calls[0]["region"], "bd-bn")

    def test_results_are_cached(self):
        FakeDDGS.plan = {("bing,google,yahoo", None): PM_HITS}
        first = web_search.search_web("who is the pm of bd right now")
        second = web_search.search_web("who is the pm of bd right now")
        self.assertEqual(first, second)
        self.assertEqual(len(FakeDDGS.calls), 1)

    def test_nothing_found_is_an_empty_list_not_an_error(self):
        self.assertEqual(web_search.search_web("who is the pm of bd right now"), [])
        self.assertEqual(len(FakeDDGS.calls), 5)  # together, each engine alone, the first again

    def test_the_search_stops_at_its_deadline(self):
        clock = iter([0.0] + [25.0] * 10)  # started, then past the 20 s deadline
        with mock.patch("apps.ai_engine.web_search.time.monotonic", side_effect=lambda: next(clock)):
            self.assertEqual(web_search.search_web("who is the pm of bd right now"), [])
        self.assertEqual(len(FakeDDGS.calls), 1)

    @override_settings(WEB_SEARCH_ENABLED=False)
    def test_switched_off_it_searches_nothing(self):
        FakeDDGS.plan = {("bing,google,yahoo", None): PM_HITS}
        self.assertEqual(web_search.search_web("who is the pm of bd right now"), [])
        self.assertEqual(FakeDDGS.calls, [])

    def test_only_web_links_are_kept(self):
        FakeDDGS.plan = {("bing,google,yahoo", None): [_hit("Prime minister", "Bangladesh prime minister", "javascript:alert(1)"),
                                                       PM_HITS[0]]}
        results = web_search.search_web("who is the pm of bd right now")
        self.assertEqual([r["url"] for r in results], [PM_HITS[0]["href"]])

    def test_an_empty_query_searches_nothing(self):
        self.assertEqual(web_search.search_web("   "), [])
        self.assertEqual(FakeDDGS.calls, [])
