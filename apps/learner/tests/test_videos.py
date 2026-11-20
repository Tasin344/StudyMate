"""YouTube video suggestions: query, filters, ranking against the notes, fallbacks.

Every HTTP call is mocked: ``requests.get`` of apps.learner.videos answers like
the YouTube Data API v3 (search.list, then videos.list) or fails the way the
network through Tor really fails (an HTML 403 page, a dropped connection).
"""

from __future__ import annotations

from collections import Counter
from unittest import mock

import requests
from django.core.cache import cache
from django.test import SimpleTestCase, TestCase, override_settings

from apps.learner import videos

SEARCH = videos.SEARCH_URL
DETAILS = videos.VIDEOS_URL


class FakeResponse:
    def __init__(self, status=200, json_data=None, text=None, content_type="application/json"):
        self.status_code = status
        self._json = json_data
        self.headers = {"Content-Type": content_type}
        if text is None:
            import json as _json

            text = _json.dumps(json_data) if json_data is not None else ""
        self.text = text

    def json(self):
        if self._json is None:
            raise ValueError("No JSON object could be decoded")
        return self._json


def video(vid, title, *, channel="Channel", description="", duration="PT10M", views=1000, audio=None):
    snippet = {
        "title": title,
        "channelTitle": channel,
        "description": description,
        "thumbnails": {"medium": {"url": f"https://i.ytimg.com/vi/{vid}/mqdefault.jpg"}},
    }
    if audio:
        snippet["defaultAudioLanguage"] = audio
    return {
        "id": vid,
        "snippet": snippet,
        "contentDetails": {"duration": duration},
        "statistics": {"viewCount": str(views)},
    }


class FakeYouTube:
    """Answers search.list and videos.list; records every call."""

    def __init__(self, items, *, failures=None):
        self.items = items
        self.calls: list[dict] = []
        #: Responses (or exceptions) returned before the real answers, in order.
        self.failures = list(failures or [])

    def __call__(self, url, params=None, timeout=None, proxies=None, **kwargs):
        self.calls.append({"url": url, "params": dict(params or {}), "timeout": timeout, "proxies": proxies})
        if self.failures:
            failure = self.failures.pop(0)
            if isinstance(failure, BaseException):
                raise failure
            return failure
        if url == SEARCH:
            return FakeResponse(json_data={"items": [{"id": {"kind": "youtube#video", "videoId": v["id"]},
                                                      "snippet": v["snippet"]} for v in self.items]})
        if url == DETAILS:
            wanted = (params or {}).get("id", "").split(",")
            return FakeResponse(json_data={"items": [v for v in self.items if v["id"] in wanted]})
        raise AssertionError(f"unexpected URL {url}")


QUOTA = FakeResponse(403, {"error": {"code": 403, "message": "The request cannot be completed because you have "
                                     "exceeded your quota.", "errors": [{"reason": "quotaExceeded"}]}})
BAD_KEY = FakeResponse(400, {"error": {"code": 400, "message": "API key not valid.",
                                       "errors": [{"reason": "keyInvalid"}]}})
HTML_403 = FakeResponse(403, None, text="<!DOCTYPE html><html><title>Error 403 (Forbidden)!!1</title></html>",
                        content_type="text/html; charset=UTF-8")

NOTES = [
    {"text": "Linear discriminant analysis (LDA) finds a projection that maximises class separation: the "
             "between-class scatter over the within-class scatter. The discriminant direction is used for "
             "dimensionality reduction before classification.",
     "document": "Lecture 6 - LDA.pdf", "page": "4", "similarity": 0.62},
    {"text": "Fisher's criterion compares the scatter of the projected class means with the scatter inside "
             "each class.", "document": "Lecture 6 - LDA.pdf", "page": "5", "similarity": 0.41},
]

LDA_VIDEOS = [
    video("aaaaaaaaaaa", "Linear Discriminant Analysis (LDA) clearly explained", channel="StatQuest",
          description="LDA projection, class separation, between-class scatter and within-class scatter, "
                      "dimensionality reduction.", duration="PT15M12S", views=900_000),
    video("bbbbbbbbbbb", "Top 10 funny cat videos LDA party", channel="Cats",
          description="Funny cats compilation. Subscribe!", duration="PT8M", views=50_000_000),
    video("ccccccccccc", "LDA in 40 seconds #shorts", duration="PT40S", views=2_000_000,
          description="discriminant projection class separation"),
    video("ddddddddddd", "تحليل التمييز الخطي LDA شرح", channel="Arabic channel", duration="PT20M",
          description="discriminant projection"),
    video("eeeeeeeeeee", "Machine learning full course live stream", duration="PT5H", views=3_000_000,
          description="LDA discriminant projection class separation scatter"),
    video("fffffffffff", "LDA বাংলা টিউটোরিয়াল - লিনিয়ার ডিসক্রিমিন্যান্ট অ্যানালাইসিস", channel="Bangla ML",
          description="discriminant projection class separation", duration="PT18M", views=20_000, audio="bn"),
    video("ggggggggggg", "Fisher LDA projection and scatter matrices, lecture", channel="NPTEL",
          description="Fisher criterion, between-class and within-class scatter, projection.",
          duration="PT48M", views=120_000, audio="en"),
]


class PureHelperTests(SimpleTestCase):
    def test_iso_durations(self):
        self.assertEqual(videos.parse_duration("PT15M12S"), 912)
        self.assertEqual(videos.parse_duration("PT1H2M3S"), 3723)
        self.assertEqual(videos.parse_duration("PT45S"), 45)
        self.assertEqual(videos.parse_duration("P1DT1S"), 86401)
        self.assertEqual(videos.parse_duration("P0D"), 0)
        self.assertEqual(videos.parse_duration("nonsense"), 0)

    def test_scripts(self):
        self.assertEqual(videos.script_of("Linear Discriminant Analysis"), "latin")
        self.assertEqual(videos.script_of("লিনিয়ার রিগ্রেশন বাংলা"), "bengali")
        self.assertEqual(videos.script_of("تحليل التمييز الخطي LDA"), "other")
        self.assertEqual(videos.script_of("एलडीए हिंदी में LDA"), "other")
        self.assertEqual(videos.script_of("LDA 🔥🔥 explained!!"), "latin")

    def test_language_filter(self):
        self.assertTrue(videos.language_ok("LDA explained", "en"))
        self.assertTrue(videos.language_ok("LDA বাংলা", "en"))  # Bengali is kept, only lower
        self.assertFalse(videos.language_ok("تحليل التمييز الخطي LDA شرح", "en"))
        self.assertFalse(videos.language_ok("LDA in Hindi", "en"))
        self.assertFalse(videos.language_ok("تحليل التمييز الخطي", "bn"))
        self.assertTrue(videos.language_ok("LDA bangla tutorial", "bn"))

    def test_search_link(self):
        self.assertEqual(videos.search_url("LDA machine learning"),
                         "https://www.youtube.com/results?search_query=LDA+machine+learning")
        from urllib.parse import parse_qs, urlparse

        link = videos.search_url("লিনিয়ার রিগ্রেশন")
        self.assertTrue(link.startswith("https://www.youtube.com/results?search_query=%E0%A6"), link)
        self.assertEqual(parse_qs(urlparse(link).query)["search_query"], ["লিনিয়ার রিগ্রেশন"])

    def test_query_adds_the_subject_and_bangla(self):
        self.assertEqual(videos.build_query("LDA", "Machine Learning", "en"), "LDA Machine Learning")
        self.assertEqual(videos.build_query("LDA", "Machine Learning", "bn"), "LDA Machine Learning bangla")
        # A subject already in the topic is not repeated.
        self.assertEqual(videos.build_query("machine learning basics", "Machine Learning", "en"),
                         "machine learning basics")
        self.assertEqual(videos.build_query("লিনিয়ার রিগ্রেশন", "", "bn"), "লিনিয়ার রিগ্রেশন")

    def test_course_subject_drops_codes_and_numbers(self):
        course = mock.Mock(title="Software Development IV", code="CSE401")
        self.assertEqual(videos.course_subject(course), "Software Development")
        # A title that is only a code: the department of the course code.
        self.assertEqual(videos.course_subject(mock.Mock(title="SDP4", code="CSE 111")), "computer science")
        self.assertEqual(videos.course_subject(mock.Mock(title="XYZ", code="")), "")
        self.assertEqual(videos.course_subject(mock.Mock(title="Biology", code="BIO 101")), "Biology")
        self.assertEqual(videos.course_subject(mock.Mock(title="Introduction to Machine Learning", code="")),
                         "Machine Learning")


class RankingTests(SimpleTestCase):
    def candidates(self):
        return [videos.candidate_from_api(item, position) for position, item in enumerate(LDA_VIDEOS)]

    def test_shorts_streams_and_other_scripts_are_dropped(self):
        ranked = videos.rank(self.candidates(), NOTES, topic="LDA", language="en", shown=10)
        ids = [v["id"] for v in ranked]
        self.assertNotIn("ccccccccccc", ids)  # 40 s short
        self.assertNotIn("eeeeeeeeeee", ids)  # 5 h stream
        self.assertNotIn("ddddddddddd", ids)  # Arabic title
        self.assertIn("fffffffffff", ids)  # Bengali title kept in English mode

    def test_the_video_matching_the_notes_beats_a_popular_off_topic_one(self):
        ranked = videos.rank(self.candidates(), NOTES, topic="LDA", language="en", shown=10)
        ids = [v["id"] for v in ranked]
        self.assertEqual(ids[0], "aaaaaaaaaaa")
        self.assertGreater(ids.index("bbbbbbbbbbb"), ids.index("ggggggggggg"))
        self.assertEqual(ids[-1], "bbbbbbbbbbb")

    def test_each_pick_explains_itself_with_terms_and_source(self):
        top = videos.rank(self.candidates(), NOTES, topic="LDA", language="en", shown=1)[0]
        self.assertTrue({"projection", "scatter", "separation"} & set(top["why"]), top["why"])
        self.assertLessEqual(len(top["why"]), 4)
        self.assertEqual(top["from"], {"document": "Lecture 6 - LDA.pdf", "page": "4"})
        self.assertEqual(top["url"], "https://www.youtube.com/watch?v=aaaaaaaaaaa")
        self.assertEqual(top["thumbnail"], "https://i.ytimg.com/vi/aaaaaaaaaaa/mqdefault.jpg")
        self.assertEqual(top["duration_seconds"], 912)
        self.assertEqual(top["views"], 900_000)
        self.assertEqual(top["channel"], "StatQuest")
        self.assertTrue(0 <= top["match"] <= 100)
        off_topic = [v for v in videos.rank(self.candidates(), NOTES, topic="LDA", language="en", shown=10)
                     if v["id"] == "bbbbbbbbbbb"][0]
        self.assertEqual(off_topic["why"], [])
        self.assertLess(off_topic["match"], top["match"])

    def test_bangla_prefers_bengali_and_banglish_titles(self):
        ranked = videos.rank(self.candidates(), NOTES, topic="LDA", language="bn", shown=10)
        self.assertEqual(ranked[0]["id"], "fffffffffff")

    def test_why_names_words_of_the_topic_not_words_of_the_whole_course(self):
        # Live: "ensure, data, quality, reliability" - words found all over a
        # project proposal - explained a prompt-injection video. With the
        # course's word counts the topic's own words come first, and words in
        # more than a third of the course's passages never show.
        notes = [
            {"text": "Prompt injection: malicious instructions hidden in a document make the system ignore its rules. "
                     "The system must ensure data quality.", "document": "Proposal.pdf", "page": "2"},
            {"text": "Defences against prompt injection: delimiters, a nonce and instruction isolation keep the "
                     "system safe. The system must ensure data quality.", "document": "Proposal.pdf", "page": "3"},
        ]
        course_df = (40, Counter({"system": 30, "ensure": 22, "data": 25, "quality": 18, "malicious": 2,
                                  "instruction": 3, "delimiter": 1, "nonce": 1, "isolation": 2, "rule": 4,
                                  "injection": 2, "prompt": 3, "defence": 1, "safe": 3, "hidden": 2, "ignore": 2}))
        video = videos.candidate_from_api({
            "id": "iiiiiiiiiii", "snippet": {
                "title": "Prompt Injection Attacks Explained", "channelTitle": "Sec",
                "description": "How malicious instructions, delimiters and isolation stop attacks on your system; "
                               "ensure data quality.",
                "thumbnails": {"medium": {"url": "https://i.ytimg.com/vi/iiiiiiiiiii/mqdefault.jpg"}}},
            "contentDetails": {"duration": "PT10M"}, "statistics": {"viewCount": "1000"}}, 0)
        top = videos.rank([video], notes, topic="prompt injection", language="en", shown=1, course_df=course_df)[0]
        self.assertTrue(top["why"], top)
        self.assertEqual(set(top["why"][:2]) & {"malicious", "delimiter", "isolation", "instruction"},
                         set(top["why"][:2]), top["why"])
        for generic in ("system", "ensure", "data"):
            self.assertNotIn(generic, top["why"])

    def test_why_and_quote_come_from_the_sentence_about_the_topic(self):
        # Live: a proposal mentions prompt injection in one objective; the
        # passage's other sentences (quiz quality, reliability) explained the
        # videos. Only the sentence that names the topic counts, and the card
        # quotes it.
        notes = [{"text": "f. To ensure security through per-user data isolation, upload validation and defense "
                          "against prompt injection.\ng. To evaluate quiz quality and the reliability of answers.",
                  "document": "SDP Proposal.pdf", "page": "2"}]
        video = videos.candidate_from_api({
            "id": "jjjjjjjjjjj", "snippet": {
                "title": "Prompt Injection Attack Explained", "channelTitle": "Sec",
                "description": "Defense, security and isolation against prompt injection - and the quality and "
                               "reliability of LLM answers.",
                "thumbnails": {}},
            "contentDetails": {"duration": "PT8M"}, "statistics": {"viewCount": "500"}}, 0)
        top = videos.rank([video], notes, topic="prompt injection", language="en", shown=1)[0]
        self.assertTrue({"security", "defense", "isolation"} & set(top["why"]), top["why"])
        self.assertFalse({"quality", "reliability"} & set(top["why"]), top["why"])
        self.assertIn("prompt injection", top["quote"].lower())
        self.assertNotIn("quiz quality", top["quote"])
        self.assertLessEqual(len(top["quote"]), 200)
        self.assertEqual(top["from"], {"document": "SDP Proposal.pdf", "page": "2"})

    def test_without_notes_the_topic_still_ranks(self):
        ranked = videos.rank(self.candidates(), [], topic="Linear discriminant analysis", language="en", shown=3)
        self.assertEqual(ranked[0]["id"], "aaaaaaaaaaa")
        self.assertIsNone(ranked[0]["from"])
        self.assertEqual(len(ranked), 3)

    def test_unsafe_thumbnails_are_rebuilt_from_the_id(self):
        item = video("hhhhhhhhhhh", "LDA", duration="PT5M")
        item["snippet"]["thumbnails"]["medium"]["url"] = "http://evil.example/x.jpg"
        self.assertEqual(videos.candidate_from_api(item, 0)["thumbnail"],
                         "https://i.ytimg.com/vi/hhhhhhhhhhh/mqdefault.jpg")


@override_settings(YOUTUBE_API_KEY="test-key", VIDEO_SUGGESTIONS_ENABLED=True, AI_HTTP_PROXY="",
                   YOUTUBE_MAX_ROTATIONS=3, YOUTUBE_SEARCH_RESULTS=15, VIDEO_SUGGESTIONS_SHOWN=4)
class FetchTests(SimpleTestCase):
    def setUp(self):
        cache.clear()

    def fetch(self, fake, query="LDA Machine Learning", language="en"):
        with mock.patch("apps.learner.videos.requests.get", side_effect=fake):
            return videos.fetch_candidates(query, language)

    def test_search_then_details_with_safe_parameters(self):
        fake = FakeYouTube(LDA_VIDEOS)
        found = self.fetch(fake)
        self.assertEqual(len(found), len(LDA_VIDEOS))
        self.assertEqual([c["url"] for c in fake.calls], [SEARCH, DETAILS])
        params = fake.calls[0]["params"]
        self.assertEqual(params["type"], "video")
        self.assertEqual(params["videoEmbeddable"], "true")
        self.assertEqual(params["safeSearch"], "strict")
        self.assertEqual(params["relevanceLanguage"], "en")
        self.assertEqual(params["regionCode"], "BD")
        self.assertEqual(params["maxResults"], 15)
        self.assertEqual(params["q"], "LDA Machine Learning")
        self.assertEqual(fake.calls[1]["params"]["part"], "snippet,contentDetails,statistics")
        self.assertIsNone(fake.calls[0]["proxies"])

    def test_results_are_cached_per_query_and_language(self):
        fake = FakeYouTube(LDA_VIDEOS)
        self.fetch(fake)
        self.fetch(fake)
        self.assertEqual(len(fake.calls), 2)  # the second lookup came from the cache
        self.fetch(fake, language="bn")
        self.assertEqual(len(fake.calls), 4)
        self.assertEqual(fake.calls[2]["params"]["relevanceLanguage"], "bn")

    def test_quota_exceeded_is_remembered_and_not_retried(self):
        fake = FakeYouTube(LDA_VIDEOS, failures=[QUOTA])
        with self.assertRaises(videos.YouTubeUnavailable) as caught:
            self.fetch(fake)
        self.assertEqual(caught.exception.reason, "quota")
        with self.assertRaises(videos.YouTubeUnavailable):
            self.fetch(fake, query="something else")
        self.assertEqual(len(fake.calls), 1)

    def test_an_invalid_key_is_unavailable(self):
        fake = FakeYouTube(LDA_VIDEOS, failures=[BAD_KEY])
        with self.assertRaises(videos.YouTubeUnavailable) as caught:
            self.fetch(fake)
        self.assertEqual(caught.exception.reason, "key")

    @override_settings(YOUTUBE_API_KEY="")
    def test_no_key_makes_no_request(self):
        fake = FakeYouTube(LDA_VIDEOS)
        with self.assertRaises(videos.YouTubeUnavailable) as caught:
            self.fetch(fake)
        self.assertEqual(caught.exception.reason, "off")
        self.assertEqual(fake.calls, [])

    @override_settings(VIDEO_SUGGESTIONS_ENABLED=False)
    def test_switched_off_makes_no_request(self):
        fake = FakeYouTube(LDA_VIDEOS)
        with self.assertRaises(videos.YouTubeUnavailable):
            self.fetch(fake)
        self.assertEqual(fake.calls, [])

    def test_offline_without_a_proxy_fails_once(self):
        fake = FakeYouTube(LDA_VIDEOS, failures=[requests.exceptions.ConnectionError("Network is unreachable")] * 5)
        with self.assertRaises(videos.YouTubeUnavailable) as caught:
            self.fetch(fake)
        self.assertEqual(caught.exception.reason, "offline")
        self.assertEqual(len(fake.calls), 1)

    @override_settings(AI_HTTP_PROXY="socks5h://127.0.0.1:9050")
    def test_a_blocked_exit_gets_a_new_tor_circuit(self):
        fake = FakeYouTube(LDA_VIDEOS, failures=[HTML_403, requests.exceptions.ChunkedEncodingError("cut off")])
        found = self.fetch(fake)
        self.assertEqual(len(found), len(LDA_VIDEOS))
        proxies = [c["proxies"]["https"] for c in fake.calls]
        self.assertEqual(len(proxies), 4)
        self.assertEqual(len(set(proxies[:3])), 3, proxies)  # a new circuit after each failure
        for proxy in proxies:
            self.assertTrue(proxy.startswith("socks5h://"), proxy)
            self.assertTrue(proxy.endswith("@127.0.0.1:9050") or proxy == "socks5h://127.0.0.1:9050", proxy)

    @override_settings(AI_HTTP_PROXY="socks5h://127.0.0.1:9050")
    def test_rotations_are_bounded(self):
        fake = FakeYouTube(LDA_VIDEOS, failures=[HTML_403] * 20)
        with self.assertRaises(videos.YouTubeUnavailable) as caught:
            self.fetch(fake)
        self.assertEqual(caught.exception.reason, "blocked")
        self.assertEqual(len(fake.calls), 4)  # the first try + YOUTUBE_MAX_ROTATIONS

    @override_settings(AI_HTTP_PROXY="socks5h://127.0.0.1:9050", YOUTUBE_DEADLINE=5.0)
    def test_the_overall_deadline_stops_rotating(self):
        fake = FakeYouTube(LDA_VIDEOS, failures=[HTML_403] * 20)
        ticks = [0.0, 0.0, 1.0, 6.0]

        def clock():
            return ticks.pop(0) if len(ticks) > 1 else ticks[0]

        with mock.patch("apps.learner.videos.time.monotonic", side_effect=clock):
            with self.assertRaises(videos.YouTubeUnavailable) as caught:
                self.fetch(fake)
        self.assertEqual(caught.exception.reason, "timeout")
        self.assertLessEqual(len(fake.calls), 2)

    def test_garbage_is_unavailable_not_an_exception(self):
        fake = FakeYouTube(LDA_VIDEOS, failures=[FakeResponse(200, None, text="<html>cut")])
        with self.assertRaises(videos.YouTubeUnavailable):
            self.fetch(fake)

    def test_an_empty_search_is_cached_too(self):
        fake = FakeYouTube([])
        self.assertEqual(self.fetch(fake), [])
        self.assertEqual(self.fetch(fake), [])
        self.assertEqual(len(fake.calls), 1)  # no videos.list for zero ids; cached


@override_settings(YOUTUBE_API_KEY="test-key", VIDEO_SUGGESTIONS_ENABLED=True, AI_HTTP_PROXY="",
                   VIDEO_SUGGESTIONS_SHOWN=4)
class SuggestTests(TestCase):
    """``suggest_videos`` for a student's course, with the notes found by the tutor's own search."""

    def setUp(self):
        from apps.learner.tests.factories import make_course, make_user

        cache.clear()
        self.user = make_user()
        self.course = make_course(self.user, code="CSE 445", title="Machine Learning")

    def suggest(self, fake, **kwargs):
        with mock.patch("apps.learner.videos.notes_for", return_value=NOTES), \
                mock.patch("apps.learner.videos.requests.get", side_effect=fake):
            return videos.suggest_videos(self.user, self.course, **kwargs)

    def test_a_ranked_list_for_a_request(self):
        fake = FakeYouTube(LDA_VIDEOS)
        result = self.suggest(fake, q="suggest some youtube videos on LDA please")
        self.assertEqual(result["source"], "youtube")
        self.assertEqual(result["topic"], "LDA")
        self.assertEqual(result["query"], "LDA Machine Learning")
        self.assertEqual(result["language"], "en")
        self.assertEqual(len(result["videos"]), 4)
        self.assertEqual(result["videos"][0]["id"], "aaaaaaaaaaa")
        self.assertEqual(result["search_url"], videos.search_url("LDA Machine Learning"))

    def test_bangla_request(self):
        fake = FakeYouTube(LDA_VIDEOS)
        result = self.suggest(fake, q="LDA er upor bangla video dao")
        self.assertEqual(result["language"], "bn")
        self.assertEqual(result["topic"], "LDA")
        self.assertEqual(result["query"], "LDA Machine Learning bangla")
        self.assertEqual(fake.calls[0]["params"]["relevanceLanguage"], "bn")
        self.assertEqual(result["videos"][0]["id"], "fffffffffff")

    def test_over_quota_gives_a_search_link_not_an_error(self):
        result = self.suggest(FakeYouTube(LDA_VIDEOS, failures=[QUOTA]), q="LDA")
        self.assertEqual(result["source"], "search_link")
        self.assertEqual(result["videos"], [])
        self.assertTrue(result["search_url"].startswith("https://www.youtube.com/results?search_query=LDA"))

    def test_an_unexpected_failure_is_a_search_link(self):
        result = self.suggest(FakeYouTube(LDA_VIDEOS, failures=[RuntimeError("boom")]), q="LDA")
        self.assertEqual(result["source"], "search_link")

    def test_the_concept_names_the_topic_and_its_source(self):
        from apps.learner.models import Concept

        concept = Concept.objects.create(course=self.course, name="Fisher criterion",
                                         description="Fisher's criterion compares projected class means.")
        fake = FakeYouTube(LDA_VIDEOS)
        result = self.suggest(fake, concept=concept)
        self.assertEqual(result["topic"], "Fisher criterion")
        self.assertTrue(result["query"].startswith("Fisher criterion"))

    def test_an_empty_request_falls_back_to_the_course(self):
        result = self.suggest(FakeYouTube(LDA_VIDEOS), q="suggest some videos")
        self.assertEqual(result["topic"], "Machine Learning")

    def test_notes_come_from_the_students_own_course(self):
        from apps.learner.tests.factories import make_course, make_user

        other = make_user("other")
        other_course = make_course(other, code="X", title="Other")
        with mock.patch("apps.ai_engine.rag.RAGService.search") as search:
            search.return_value = mock.Mock(chunks=[], top_similarity=0.0)
            videos.notes_for(self.user, self.course, "LDA")
        kwargs = search.call_args.kwargs
        self.assertEqual(kwargs["user_id"], str(self.user.id))
        self.assertEqual(kwargs["course_id"], str(self.course.id))
        self.assertNotEqual(kwargs["course_id"], str(other_course.id))

    def test_notes_never_break_the_list(self):
        with mock.patch("apps.ai_engine.rag.RAGService.search", side_effect=RuntimeError("chroma down")):
            self.assertEqual(videos.notes_for(self.user, self.course, "LDA"), [])
