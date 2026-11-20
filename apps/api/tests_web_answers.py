"""The tutor answers from the web: a question the course material does not
cover, or an explicit "search the web and tell me ...".

It used to answer both with "This answer was not found in your uploaded
material ... ask the AI tutor to run a web search", while nothing in the app
could ask for one. Web results are stored with the answer (``web_source``) and
labelled in the UI as external. The search itself is faked (see
apps/ai_engine/tests_web_search.py); the model is the offline provider, which
quotes the results it was given.
"""

from __future__ import annotations

from unittest import mock

from django.test import override_settings
from django.urls import reverse

from apps.ai_engine.gemini_client import GeminiClient
from apps.api.tests_ai_limits import _ChatBase, _sse_events
from apps.chat.models import Message
from apps.core.models import UsageEvent

PM_RESULTS = [
    {"title": "Prime Minister of Bangladesh - Wikipedia", "url": "https://en.wikipedia.org/wiki/Prime_Minister_of_Bangladesh",
     "snippet": "Tarique Rahman is the current prime minister of Bangladesh, in office since 17 February 2026.",
     "source": "web"},
    {"title": "List of prime ministers of Bangladesh", "url": "https://en.wikipedia.org/wiki/List_of_prime_ministers_of_Bangladesh",
     "snippet": "Tarique Rahman, the current prime minister of Bangladesh, since 17 February 2026.", "source": "web"},
]
PM_QUESTION = "who is the pm of bd right now?"
COVERED_QUESTION = "What do vector databases store embeddings for?"


def _stream(client, session, course, question, **extra):
    response = client.post(
        reverse("api:chat-ask-stream", args=[str(session.id)]),
        {"question": question, "course": str(course.id), **extra}, format="json",
    )
    return _sse_events(response)


def _done(events):
    return next(e for e in events if e.get("done"))


@override_settings(WEB_SEARCH_ENABLED=True, TUTOR_WEB_FALLBACK="auto")
class WebAnswerTests(_ChatBase):
    def setUp(self):
        super().setUp()
        patcher = mock.patch("apps.api.chat_web.search_web", return_value=PM_RESULTS)
        self.search = patcher.start()
        self.addCleanup(patcher.stop)

    def _assert_web_answer(self, done):
        answer = done["answer"]
        self.assertEqual(answer["answer_status"], Message.AnswerStatus.WEB_SOURCE)
        self.assertIn("Tarique Rahman", answer["content"])
        self.assertNotIn("not found in your uploaded material", answer["content"].lower())
        self.assertEqual([r["url"] for r in answer["web_results"]], [r["url"] for r in PM_RESULTS])
        self.assertFalse(done["not_found"])

    def test_a_question_the_material_does_not_cover_is_answered_from_the_web(self):
        events = _stream(self.client, self.session, self.course, PM_QUESTION)
        searching = [e["web_search"] for e in events if "web_search" in e]
        self.assertEqual(searching, [{"query": "who is the pm of bd right now?"}], "the student sees what is searched")
        done = _done(events)
        self._assert_web_answer(done)
        self.assertEqual(done["answer"]["metadata"]["web"], {"query": "who is the pm of bd right now?", "found": True})
        self.search.assert_called_once()
        self.assertTrue(UsageEvent.objects.filter(user=self.user, event_type=UsageEvent.EventType.WEB_SEARCH).exists())

    def test_search_the_web_goes_to_the_web_even_when_the_material_covers_it(self):
        events = _stream(self.client, self.session, self.course,
                         "search the web and tell me what vector databases store embeddings for")
        self.assertEqual(self.search.call_args.args[0], "what vector databases store embeddings for")
        self._assert_web_answer(_done(events))

    def test_search_the_web_does_not_search_the_material(self):
        from apps.ai_engine.rag import RAGService

        with mock.patch.object(RAGService, "search", side_effect=AssertionError("material searched")):
            events = _stream(self.client, self.session, self.course, "search the web and tell me who is the pm of bd right now")
        self.assertFalse([e for e in events if "retrieval_query" in e and not e.get("done")])
        self._assert_web_answer(_done(events))

    def test_a_bangla_request_searches_without_the_request_words(self):
        events = _stream(self.client, self.session, self.course, "ইন্টারনেটে খুঁজে বলো বাংলাদেশের প্রধানমন্ত্রী কে")
        queries = [c.args[0] for c in self.search.call_args_list]
        self.assertTrue(queries)
        self.assertTrue(all("ইন্টারনেটে" not in q and "খুঁজে" not in q for q in queries), queries)
        done = _done(events)
        self.assertEqual(done["answer"]["answer_status"], Message.AnswerStatus.WEB_SOURCE)
        self.assertEqual(done["answer"]["language"], "bn")

    def test_a_bangla_request_searches_in_english_first(self):
        # Seen live: the Bangla results for "who is the president" did not name him;
        # the English translation the tutor makes for Bangla questions does better.
        from apps.ai_engine.language import QueryUnderstanding, detect_language
        from apps.ai_engine.rag import RAGService

        asked = "বাংলাদেশের রাষ্ট্রপতি কে"

        def understand(self_, text, **kwargs):
            return QueryUnderstanding(text, detect_language(text), "who is the president of Bangladesh", "llm")

        self.search.return_value = []
        with mock.patch.object(RAGService, "understand", understand):
            for path in ("api:chat-ask-stream", "api:chat-ask"):
                self.search.reset_mock()
                response = self.client.post(reverse(path, args=[str(self.session.id)]),
                                            {"question": f"ইন্টারনেটে খুঁজে বলো {asked}", "course": str(self.course.id)},
                                            format="json")
                if path == "api:chat-ask-stream":
                    _sse_events(response)  # the stream runs when it is read
                queries = [c.args[0] for c in self.search.call_args_list]
                self.assertEqual(queries, ["who is the president of Bangladesh", asked], path)

    def test_strict_mode_keeps_to_the_material_and_offers_the_web(self):
        self.session.strict_mode = True
        self.session.save(update_fields=["strict_mode"])
        done = _done(_stream(self.client, self.session, self.course, PM_QUESTION))
        self.assertEqual(done["answer"]["answer_status"], Message.AnswerStatus.NOT_FOUND)
        self.assertEqual(done["answer"]["metadata"]["web"], {"offer": True})
        self.assertTrue(done["web_search_available"])
        self.search.assert_not_called()

    def test_the_search_the_web_button_answers_from_the_web_in_strict_mode(self):
        self.session.strict_mode = True
        self.session.save(update_fields=["strict_mode"])
        done = _done(_stream(self.client, self.session, self.course, PM_QUESTION, web_search=True))
        self._assert_web_answer(done)

    def test_when_the_web_has_nothing_the_tutor_says_so(self):
        self.search.return_value = []
        done = _done(_stream(self.client, self.session, self.course, PM_QUESTION))
        answer = done["answer"]
        self.assertEqual(answer["answer_status"], Message.AnswerStatus.NOT_FOUND)
        self.assertIn("web search found nothing", answer["content"].lower())
        self.assertEqual(answer["metadata"]["web"], {"query": "who is the pm of bd right now?", "found": False})

    @override_settings(TUTOR_WEB_FALLBACK="off")
    def test_switched_off_the_tutor_keeps_to_the_material(self):
        # "search the web ..." is then an ordinary question for the material.
        done = _done(_stream(self.client, self.session, self.course,
                             "search the web and tell me who is the pm of bd right now"))
        self.assertNotEqual(done["answer"]["answer_status"], Message.AnswerStatus.WEB_SOURCE)
        self.assertEqual(done["answer"]["web_results"], [])
        self.assertNotIn("web", done["answer"]["metadata"])
        self.assertFalse(done["web_search_available"])
        self.search.assert_not_called()

    def test_text_streamed_before_a_not_found_is_cleared_before_the_web_answer(self):
        # The model saw passages, wrote its not-found marker; the web answer
        # replaces that text instead of being appended to it.
        def stream(prompt, **kwargs):
            if "EXTERNAL web search results" in prompt:
                yield "Tarique Rahman is the prime minister [1]."
            else:
                yield "NOT_FOUND_IN_MATERIAL"

        with mock.patch.object(GeminiClient, "generate_stream", side_effect=stream):
            events = _stream(self.client, self.session, self.course, COVERED_QUESTION)
        kinds = [("token" if "token" in e else "reset" if e.get("reset") else "web" if "web_search" in e else None)
                 for e in events]
        kinds = [k for k in kinds if k]
        self.assertEqual(kinds[:3], ["token", "reset", "web"], kinds)
        done = _done(events)
        self.assertEqual(done["answer"]["answer_status"], Message.AnswerStatus.WEB_SOURCE)
        self.assertEqual(done["answer"]["content"], "Tarique Rahman is the prime minister [1].")

    def test_the_web_prompt_carries_today_and_the_results_as_data(self):
        prompts = []

        def stream(prompt, **kwargs):
            prompts.append((prompt, kwargs.get("system_instruction") or ""))
            yield "Tarique Rahman [1]."

        with mock.patch.object(GeminiClient, "generate_stream", side_effect=stream):
            _stream(self.client, self.session, self.course, "search the web and tell me who is the pm of bd right now")
        prompt, system = prompts[-1]
        self.assertIn("Today's date is", prompt)
        self.assertIn("Tarique Rahman is the current prime minister", prompt)
        self.assertIn("EXTERNAL web search results", prompt)
        self.assertIn("ONLY", system)

    def test_the_answer_without_streaming_also_uses_the_web(self):
        response = self.client.post(
            reverse("api:chat-ask", args=[str(self.session.id)]),
            {"question": PM_QUESTION, "course": str(self.course.id)}, format="json",
        )
        self.assertEqual(response.status_code, 200, response.data)
        answer = response.data["answer"]
        self.assertEqual(answer["answer_status"], Message.AnswerStatus.WEB_SOURCE)
        self.assertIn("Tarique Rahman", answer["content"])
        self.assertNotIn("not found in your uploaded material", answer["content"].lower())

    def test_a_web_answer_is_not_checked_against_the_material(self):
        done = _done(_stream(self.client, self.session, self.course, PM_QUESTION))
        self.assertFalse(done["verifying"])


@override_settings(WEB_SEARCH_ENABLED=False)
class WebSearchSwitchedOffTests(_ChatBase):
    def test_without_web_search_the_answer_is_the_usual_not_found(self):
        with mock.patch("apps.api.chat_web.search_web") as search:
            done = _done(_stream(self.client, self.session, self.course, PM_QUESTION))
        self.assertEqual(done["answer"]["answer_status"], Message.AnswerStatus.NOT_FOUND)
        self.assertIn("not found in your uploaded material", done["answer"]["content"].lower())
        self.assertFalse(done["web_search_available"])
        search.assert_not_called()
