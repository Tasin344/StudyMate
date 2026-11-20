"""The tutor suggests YouTube videos: the intent, the chat turn and the API.

Asking the tutor for videos ("youtube video on LDA", "ভিডিও দাও") gets a short
reply with video cards (an SSE ``videos`` event, stored in the answer's
metadata) instead of a model answer; it asks no model and is not one of the
day's AI questions. GET /api/learner/videos/ gives the same list for a topic or
a concept. YouTube itself is always mocked here.
"""

from __future__ import annotations

import json
from unittest import mock

from django.core.cache import cache
from django.test import SimpleTestCase, override_settings
from django.urls import reverse

from apps.ai_engine.intents import VIDEOS, classify_intent, mentions_bangla, video_topic
from apps.api.tests import APITestCase
from apps.chat.models import ChatSession, Message

VIDEO_REQUESTS = [
    ("youtube video on LDA", "LDA"),
    ("suggest some youtube videos on photosynthesis light reactions", "photosynthesis light reactions"),
    ("Can you suggest videos about the Calvin cycle?", "Calvin cycle"),
    ("recommend a good tutorial on binary search trees", "binary search trees"),
    ("any videos on normalization in DBMS?", "normalization in DBMS"),
    ("suggest youtube classes on use case diagrams", "use case diagrams"),
    ("class video for recursion", "recursion"),
    ("I want to watch a video about TCP handshake", "TCP handshake"),
    ("LDA er upor video dao", "LDA"),
    ("recursion niye kono video suggest koro", "recursion"),
    ("ভিডিও দাও লিনিয়ার রিগ্রেশন নিয়ে", "লিনিয়ার রিগ্রেশন"),
    ("সালোকসংশ্লেষণ এর ইউটিউব ভিডিও", "সালোকসংশ্লেষণ"),
    ("youtube tutorial C++ pointers", "C++ pointers"),
    ("suggest me some videos", ""),
    ("recommend some classes on dynamic programming", "dynamic programming"),
    ("ইউটিউবে ডিপ লার্নিং এর ভালো ক্লাস", "ডিপ লার্নিং"),
    ("What are some good videos on recursion?", "recursion"),
    ("Is there any youtube video for Dijkstra's algorithm?", "Dijkstra's algorithm"),
    # "search youtube ..." and other ways students ask (seen 2026-11-20).
    ("search youtube and suggest youtube classes on recursion", "recursion"),
    ("search youtube for dynamic programming", "dynamic programming"),
    ("Search on YouTube: binary search tree", "binary search tree"),
    ("suggest youtube videos on linear search", "linear search"),
    ("youtube e search kore recursion er video dao", "recursion"),
    ("ইউটিউবে খুঁজে রিকার্শন নিয়ে ভিডিও দাও", "রিকার্শন"),
    ("রিকার্শন নিয়ে ক্লাস সাজেস্ট করো", "রিকার্শন"),
    ("recursion niye class suggest koro", "recursion"),
    ("I want to watch a lecture on graph theory", "graph theory"),
    ("any good lectures on operating system scheduling?", "operating system scheduling"),
    ("can you suggest videos to learn SQL joins", "SQL joins"),
    ("videos on machine learning", "machine learning"),
]
NOT_VIDEO_REQUESTS = [
    "What is video compression?", "explain video streaming protocols", "What is the tutorial 3 deadline?",
    "what is a class in OOP?", "suggest classes for a library management system", "suggest a class diagram",
    "hi", "summarize the youtube transcript", "what is chlorophyll?", "thanks",
    # Questions ABOUT YouTube or video technology, not requests for videos.
    "How does YouTube's recommendation algorithm work?", "What is YouTube's video encoding pipeline?",
    "explain how youtube stores videos", "ভিডিও কম্প্রেশন কী?", "ইউটিউব কিভাবে ভিডিও সাজেস্ট করে কেন",
    "How does YouTube search work?", "explain how youtube search ranks videos", "what is linear search?",
    "OOP er class ki?", "ক্লাস টেস্টের তারিখ দাও", "summarize the lecture on graphs",
    "what was covered in the lecture on Monday?", "search the web and tell me who is the pm of bd",
]


class VideoIntentTests(SimpleTestCase):
    def test_video_requests(self):
        for text, topic in VIDEO_REQUESTS:
            with self.subTest(text=text):
                intent = classify_intent(text)
                self.assertEqual(intent.kind, VIDEOS)
                self.assertEqual(video_topic(text), topic)

    def test_other_messages_are_no_video_requests(self):
        for text in NOT_VIDEO_REQUESTS:
            with self.subTest(text=text):
                self.assertNotEqual(classify_intent(text).kind, VIDEOS)

    def test_asking_for_bangla_videos(self):
        self.assertTrue(mentions_bangla("LDA video in bangla"))
        self.assertTrue(mentions_bangla("বাংলায় ভিডিও দাও"))
        self.assertFalse(mentions_bangla("youtube video on LDA"))
        self.assertEqual(video_topic("videos about the Calvin cycle in bangla"), "Calvin cycle")


PAYLOAD = {
    "query": "photosynthesis Biology", "topic": "photosynthesis", "language": "en", "source": "youtube",
    "search_url": "https://www.youtube.com/results?search_query=photosynthesis+Biology",
    "videos": [{
        "id": "aaaaaaaaaaa", "title": "Photosynthesis: light reactions", "channel": "Amoeba Sisters",
        "duration_seconds": 512, "views": 1000, "thumbnail": "https://i.ytimg.com/vi/aaaaaaaaaaa/mqdefault.jpg",
        "url": "https://www.youtube.com/watch?v=aaaaaaaaaaa", "match": 71, "why": ["chlorophyll", "light"],
        "from": {"document": "Photosynthesis notes", "page": "1"},
    }],
}


def _events(response) -> list[dict]:
    body = b"".join(response.streaming_content).decode("utf-8")
    return [json.loads(line[6:]) for line in body.splitlines() if line.startswith("data: ")]


class ChatVideoTests(APITestCase):
    def setUp(self):
        super().setUp()
        cache.clear()
        self.session = ChatSession.objects.create(user=self.user, course=self.course, title="New chat")

    def post(self, name, question, **extra):
        return self.client.post(reverse(name, args=[str(self.session.id)]),
                                {"question": question, "course": str(self.course.id), **extra}, format="json")

    def no_model(self):
        """Fails the test if any model is asked for text."""
        boom = AssertionError("a video request must not call a model")
        return mock.patch.multiple(
            "apps.ai_engine.gemini_client.GeminiClient",
            generate_stream=mock.Mock(side_effect=boom), generate=mock.Mock(side_effect=boom),
        )

    def test_stream_sends_cards_before_done_and_stores_them(self):
        with self.no_model(), mock.patch("apps.api.chat_videos.suggest_videos", return_value=PAYLOAD) as suggest:
            events = _events(self.post("api:chat-ask-stream", "suggest youtube videos on photosynthesis"))
        kinds = [next(iter(e)) for e in events]
        self.assertIn("videos", kinds)
        self.assertLess(kinds.index("videos"), max(i for i, e in enumerate(events) if e.get("done")))
        text = "".join(e.get("token", "") for e in events)
        self.assertIn("photosynthesis", text)
        self.assertIn("match your notes", text)
        video_event = next(e for e in events if "videos" in e)
        self.assertEqual(video_event["videos"]["videos"][0]["id"], "aaaaaaaaaaa")
        done = [e for e in events if e.get("done")][-1]
        self.assertEqual(done["answer"]["metadata"]["videos"]["videos"][0]["id"], "aaaaaaaaaaa")
        self.assertFalse(done["not_found"])
        self.assertFalse(done["verifying"])
        answer = Message.objects.get(session=self.session, role=Message.Role.ASSISTANT)
        self.assertEqual(answer.metadata["videos"], PAYLOAD)
        self.assertEqual(answer.answer_status, Message.AnswerStatus.CONVERSATION)
        self.assertEqual(Message.objects.filter(session=self.session, role=Message.Role.USER).count(), 1)
        self.assertEqual(suggest.call_args.kwargs["q"], "suggest youtube videos on photosynthesis")
        self.session.refresh_from_db()
        self.assertNotEqual(self.session.title, "New chat")

    def test_non_stream_ask_too(self):
        with self.no_model(), mock.patch("apps.api.chat_videos.suggest_videos", return_value=PAYLOAD):
            response = self.post("api:chat-ask", "youtube video on photosynthesis")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["answer"]["metadata"]["videos"]["source"], "youtube")
        self.assertEqual(response.data["videos"]["videos"][0]["title"], "Photosynthesis: light reactions")
        self.assertFalse(response.data["not_found"])

    def test_history_shows_the_cards(self):
        with self.no_model(), mock.patch("apps.api.chat_videos.suggest_videos", return_value=PAYLOAD):
            self.post("api:chat-ask", "youtube video on photosynthesis")
        detail = self.client.get(reverse("api:chat-detail", args=[str(self.session.id)]))
        assistant = [m for m in detail.data["messages"] if m["role"] == "assistant"][0]
        self.assertEqual(assistant["metadata"]["videos"]["videos"][0]["url"],
                         "https://www.youtube.com/watch?v=aaaaaaaaaaa")

    def test_not_one_of_the_days_ai_questions(self):
        from apps.core.models import UsageEvent

        with self.no_model(), mock.patch("apps.api.chat_videos.suggest_videos", return_value=PAYLOAD):
            self.post("api:chat-ask", "youtube video on photosynthesis")
            _events(self.post("api:chat-ask-stream", "videos about chlorophyll"))
        self.assertFalse(UsageEvent.objects.filter(user=self.user,
                                                   event_type=UsageEvent.EventType.CHAT_QUESTION).exists())

    def test_works_when_the_ai_quota_is_used_up(self):
        from django.utils import timezone

        from apps.core.usage import QuotaExceeded

        with self.no_model(), mock.patch("apps.api.chat_videos.suggest_videos", return_value=PAYLOAD), \
                mock.patch("apps.api.views_chat.enforce_quota", side_effect=QuotaExceeded(kind="question", limit=1, used=1, resets_at=timezone.now())):
            response = self.post("api:chat-ask", "youtube video on photosynthesis")
        self.assertEqual(response.status_code, 200)

    def test_bangla_request_gets_a_bangla_reply(self):
        bn = {**PAYLOAD, "language": "bn", "topic": "সালোকসংশ্লেষণ"}
        with self.no_model(), mock.patch("apps.api.chat_videos.suggest_videos", return_value=bn) as suggest:
            events = _events(self.post("api:chat-ask-stream", "সালোকসংশ্লেষণ এর ইউটিউব ভিডিও দাও"))
        text = "".join(e.get("token", "") for e in events)
        self.assertRegex(text, r"[\u0980-\u09FF]")
        self.assertEqual(suggest.call_args.kwargs["language"], "bn")

    def test_search_link_fallback_reply(self):
        link = {**PAYLOAD, "source": "search_link", "videos": []}
        with self.no_model(), mock.patch("apps.api.chat_videos.suggest_videos", return_value=link):
            response = self.post("api:chat-ask", "youtube video on photosynthesis")
        self.assertIn("YouTube", response.data["answer"]["content"])
        self.assertEqual(response.data["answer"]["metadata"]["videos"]["source"], "search_link")

    def test_an_empty_request_uses_the_previous_question(self):
        Message.objects.create(session=self.session, role=Message.Role.USER, content="What is chlorophyll?")
        with self.no_model(), mock.patch("apps.api.chat_videos.suggest_videos", return_value=PAYLOAD) as suggest:
            self.post("api:chat-ask", "suggest me some videos")
        self.assertEqual(suggest.call_args.kwargs["q"], "What is chlorophyll?")

    def test_suggestions_failing_never_reach_the_student_as_an_error(self):
        with self.no_model(), mock.patch("apps.api.chat_videos.suggest_videos", side_effect=RuntimeError("<!DOCTYPE")):
            events = _events(self.post("api:chat-ask-stream", "youtube video on photosynthesis"))
        self.assertFalse([e for e in events if "error" in e])
        video_event = next(e for e in events if "videos" in e)
        self.assertEqual(video_event["videos"]["source"], "search_link")
        self.assertNotIn("DOCTYPE", json.dumps(events))

    @override_settings(YOUTUBE_API_KEY="")
    def test_without_a_key_the_real_service_gives_a_search_link(self):
        with self.no_model():
            events = _events(self.post("api:chat-ask-stream", "youtube video on photosynthesis"))
        video_event = next(e for e in events if "videos" in e)
        self.assertEqual(video_event["videos"]["source"], "search_link")
        self.assertIn("youtube.com/results?search_query=photosynthesis", video_event["videos"]["search_url"])

    def test_normal_questions_are_untouched(self):
        with mock.patch("apps.api.chat_videos.suggest_videos") as suggest:
            self.post("api:chat-ask", "What is chlorophyll?")
        suggest.assert_not_called()


class VideoApiTests(APITestCase):
    def setUp(self):
        super().setUp()
        cache.clear()
        self.url = reverse("api:learner-videos")

    def get(self, **params):
        return self.client.get(self.url, params)

    def test_returns_the_suggestions(self):
        with mock.patch("apps.api.views_videos.suggest_videos", return_value=PAYLOAD) as suggest:
            response = self.get(course=str(self.course.id), q="photosynthesis", language="en")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["source"], "youtube")
        self.assertEqual(response.data["videos"][0]["id"], "aaaaaaaaaaa")
        self.assertEqual(suggest.call_args.kwargs["q"], "photosynthesis")
        self.assertEqual(suggest.call_args.kwargs["language"], "en")

    def test_needs_login(self):
        self.client.force_authenticate(None)
        self.assertIn(self.get(course=str(self.course.id), q="x").status_code, (401, 403))

    def test_course_must_be_the_students_own(self):
        with mock.patch("apps.api.views_videos.suggest_videos", return_value=PAYLOAD) as suggest:
            response = self.get(course=str(self.other_course.id), q="photosynthesis")
            self.assertEqual(response.status_code, 404)
            self.assertEqual(self.get(course="not-a-uuid", q="x").status_code, 404)
            self.assertEqual(self.get(q="x").status_code, 400)
        suggest.assert_not_called()

    def test_concept_must_belong_to_the_course(self):
        from apps.learner.models import Concept

        mine = Concept.objects.create(course=self.course, name="Use case diagram")
        theirs = Concept.objects.create(course=self.other_course, name="Secret")
        with mock.patch("apps.api.views_videos.suggest_videos", return_value=PAYLOAD) as suggest:
            self.assertEqual(self.get(course=str(self.course.id), concept=str(theirs.pk)).status_code, 404)
            self.assertEqual(self.get(course=str(self.course.id), concept="abc").status_code, 404)
            response = self.get(course=str(self.course.id), concept=str(mine.pk))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(suggest.call_args.kwargs["concept"], mine)

    def test_needs_a_topic_and_a_valid_language(self):
        self.assertEqual(self.get(course=str(self.course.id)).status_code, 400)
        self.assertEqual(self.get(course=str(self.course.id), q="x", language="fr").status_code, 400)
        self.assertEqual(self.get(course=str(self.course.id), q="x" * 301).status_code, 400)

    def test_how_many_videos(self):
        with mock.patch("apps.api.views_videos.suggest_videos", return_value=PAYLOAD) as suggest:
            self.get(course=str(self.course.id), q="recursion")
            self.assertIsNone(suggest.call_args.kwargs["shown"])
            self.get(course=str(self.course.id), q="recursion", shown="6")
            self.assertEqual(suggest.call_args.kwargs["shown"], 6)
            self.get(course=str(self.course.id), q="recursion", shown="50")
            self.assertEqual(suggest.call_args.kwargs["shown"], 8)
            self.assertEqual(self.get(course=str(self.course.id), q="recursion", shown="many").status_code, 400)

    @override_settings(YOUTUBE_API_KEY="")
    def test_without_a_key_a_search_link(self):
        response = self.get(course=str(self.course.id), q="use case diagram")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["source"], "search_link")
        self.assertEqual(response.data["videos"], [])
        self.assertIn("use+case+diagram", response.data["search_url"])

    def test_throttled_per_user(self):
        from apps.api.views_videos import VideoSuggestionThrottle

        with mock.patch.object(VideoSuggestionThrottle, "rate", "2/hour", create=True), \
                mock.patch("apps.api.views_videos.suggest_videos", return_value=PAYLOAD):
            codes = [self.get(course=str(self.course.id), q="x").status_code for _ in range(3)]
        self.assertEqual(codes, [200, 200, 429])
