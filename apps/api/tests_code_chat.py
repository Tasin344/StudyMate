"""Code pasted into the tutor chat (apps/api/chat_code.py).

Live QA run (2026-11-24): "explain this code: ```python def f(n): ...```" was searched in the
material and on the web by the code itself and answered "not found in your material" after 10 s.
"""

from __future__ import annotations

import json
from unittest import mock

from django.core.cache import cache
from django.test import SimpleTestCase, override_settings
from django.urls import reverse

from apps.ai_engine.gemini_client import GeminiClient
from apps.ai_engine.tests_model_fallback import BUSY, FakeSDK
from apps.api.chat_code import has_code, work_kind
from apps.api.tests import APITestCase
from apps.chat.models import ChatSession, Message
from apps.core.models import UsageEvent

FACTORIAL = "explain this code:\n```python\ndef f(n):\n    return 1 if n < 2 else n * f(n - 1)\n```"
EXPLANATION = ["This is a **recursive factorial** function.\n", "```python\nf(3) = 3 * f(2) = 6\n```\n"]

CODE = [
    FACTORIAL,
    "why does this crash?\nint main() {\n  int a[3];\n  a[5] = 1;\n  return 0;\n}",
    "what does this print\nfor i in range(3):\n    print(i * 2)",
    "fix my js\nconst x = [1, 2, 3];\nconsole.log(x.map(v => v * 2));",
    "```\nSELECT name FROM students WHERE gpa > 3.5;\n```",
]
NOT_CODE = [
    "What is recursion?",
    "Write BFS in Python",
    "What is the time complexity of BFS?\nAnd of DFS?",
    "Explain the Calvin cycle; give an example.",
    "solve x^2 - 5x + 6 = 0",
    "What does print() do in Python?",
]


WRITE = ["Write BFS in Python", "write a python program to reverse a string", "implement quicksort in C++",
         "give me java code for a linked list", "BFS er python code dao", "বাবল সর্টের কোড লিখে দাও"]
MATH = ["differentiate x^3 + 2x", "solve x^2 - 5x + 6 = 0", "what is 15% of 240?", "find the derivative of sin x",
        "x^2 - 5x + 6 = 0 সমাধান কর"]
NEITHER = ["solve the paper", "solve question 3", "solve 2(b)", "What is Python?", "Write a note on photosynthesis",
           "write an essay on the Calvin cycle", "calculate the rate of photosynthesis", "explain the second step again",
           "Why does printf print a new line in C?", "prove that the angles of a triangle add up to 180 degrees"]


class KindTests(SimpleTestCase):
    def test_kinds(self):
        for kind, messages in (("write", WRITE), ("math", MATH), ("", NEITHER), ("code", CODE)):
            for message in messages:
                with self.subTest(message=message[:40]):
                    self.assertEqual(work_kind(message), kind)


class DetectionTests(SimpleTestCase):
    def test_messages_with_code(self):
        for message in CODE:
            with self.subTest(message=message[:40]):
                self.assertTrue(has_code(message))

    def test_messages_without_code(self):
        for message in NOT_CODE:
            with self.subTest(message=message[:40]):
                self.assertFalse(has_code(message))


def _events(response) -> list[dict]:
    body = b"".join(response.streaming_content).decode("utf-8")
    return [json.loads(line[6:]) for line in body.splitlines() if line.startswith("data: ")]


@override_settings(GEMINI_API_KEY="g-key", AI_PROVIDER="auto", OPENROUTER_API_KEY="", AI_HTTP_PROXY="",
                   GEMINI_TEXT_MODEL="main-model", GEMINI_FALLBACK_MODELS=["spare-model"], AI_FALLBACK_ENABLED=True,
                   WEB_SEARCH_ENABLED=True, TUTOR_WEB_FALLBACK="auto", AI_EMBEDDINGS="local")
class CodeAnswerTests(APITestCase):
    def setUp(self):
        super().setUp()
        cache.clear()
        GeminiClient._client = None
        self.addCleanup(setattr, GeminiClient, "_client", None)
        for patcher in (mock.patch("apps.ai_engine.gemini_client.time.sleep"),
                        mock.patch("apps.api.chat_web.search_web", side_effect=AssertionError("searched the web"))):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.session = ChatSession.objects.create(user=self.user, course=self.course, title="New chat")

    def sdk(self, outcomes):
        sdk = FakeSDK(outcomes)
        patcher = mock.patch.object(GeminiClient, "_get_client", return_value=sdk)
        patcher.start()
        self.addCleanup(patcher.stop)
        return sdk

    def ask(self, question, name="api:chat-ask-stream"):
        return self.client.post(reverse(name, args=[str(self.session.id)]),
                                {"question": question, "course": str(self.course.id)}, format="json")

    def test_the_pasted_code_is_explained_by_the_model_never_searched(self):
        sdk = self.sdk({"main-model": [EXPLANATION]})
        events = _events(self.ask(FACTORIAL))
        self.assertTrue(next(e["solving"] for e in events if "solving" in e)["code"])
        answer = next(e for e in events if e.get("done"))["answer"]
        self.assertEqual(answer["answer_status"], Message.AnswerStatus.SOLUTION)
        self.assertIn("recursive factorial", answer["content"])
        self.assertTrue(answer["metadata"]["solve"]["code"])
        self.assertEqual(answer["citations"], [])
        sent = json.dumps(sdk.calls[0]["contents"], default=str)
        self.assertIn("n * f(n - 1)", sent)
        self.assertEqual(UsageEvent.objects.filter(user=self.user, event_type=UsageEvent.EventType.CHAT_QUESTION).count(), 1)

    def test_a_busy_model_says_so_and_keeps_no_half_turn(self):
        self.sdk({"main-model": [BUSY], "spare-model": [BUSY]})
        events = _events(self.ask(FACTORIAL))
        error = next(e["error"] for e in events if "error" in e)
        self.assertIn("busy", error["message"])
        self.assertFalse(Message.objects.filter(session=self.session).exists())

    def test_latex_in_the_explanation_is_stored_as_text(self):
        self.sdk({"main-model": [["The cost is \\frac{n}{2} steps."]]})
        answer = next(e for e in _events(self.ask(FACTORIAL)) if e.get("done"))["answer"]
        self.assertIn("n/2", answer["content"])
        self.assertNotIn("\\frac", answer["content"])

    def test_write_code_and_maths_problems_are_worked_out_by_the_model(self):
        for question, kind, words in (("Write BFS in Python", "write", "Write it in the language they named"),
                                      ("differentiate x^3 + 2x", "math", "maths problem")):
            with self.subTest(kind=kind):
                sdk = self.sdk({"main-model": [["**3x² + 2**"]]})
                answer = next(e for e in _events(self.ask(question)) if e.get("done"))["answer"]
                self.assertEqual(answer["answer_status"], Message.AnswerStatus.SOLUTION)
                self.assertEqual(answer["metadata"]["solve"]["kind"], kind)
                self.assertIn(words, str(sdk.calls[-1]["config"]))

    def test_the_plain_ask_endpoint_explains_code_too(self):
        self.sdk({"main-model": [EXPLANATION]})
        response = self.ask(FACTORIAL, name="api:chat-ask")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertIn("recursive factorial", response.data["answer"]["content"])
