"""API tests for the self-checking tutor: verification events, metadata and strict mode."""

from __future__ import annotations

import json
from unittest import mock

from django.test import override_settings
from django.urls import reverse

from apps.ai_engine.gemini_client import GeminiClient
from apps.api.tests import APITestCase
from apps.chat.models import ChatSession, Message
from apps.core.models import UsageEvent

QUESTION = "What do vector databases store embeddings for?"
ANSWER = (
    "Vector databases store embeddings for similarity search [1]. "
    "Cosine similarity ranks the most relevant passages [1]. "
    "Transformers were invented in 2017 by researchers at Google."
)


def _events(response) -> list[dict]:
    body = b"".join(response.streaming_content).decode("utf-8")
    return [json.loads(line[6:]) for line in body.splitlines() if line.startswith("data: ")]


def _fake_stream(text):
    def stream(self, prompt, **kwargs):
        for word in text.split(" "):
            yield word + " "
    return stream


@override_settings(TUTOR_VERIFY_ENABLED=True, TUTOR_VERIFY_LLM_JUDGE=True)
class TutorVerificationApiTests(APITestCase):
    def setUp(self):
        super().setUp()
        self.document = self.upload_document()
        self.session = ChatSession.objects.create(user=self.user, course=self.course, title="Check")

    def ask_stream(self, question=QUESTION, session=None):
        session = session or self.session
        return self.client.post(
            reverse("api:chat-ask-stream", args=[str(session.id)]),
            {"question": question, "course": str(self.course.id)},
        )

    def ask(self, question=QUESTION):
        return self.client.post(
            reverse("api:chat-ask", args=[str(self.session.id)]),
            {"question": question, "course": str(self.course.id)},
        )

    def test_the_stream_sends_the_check_after_the_answer(self):
        with mock.patch.object(GeminiClient, "generate_stream", _fake_stream(ANSWER)):
            events = _events(self.ask_stream())
        kinds = ["token" if "token" in e else "verification" if "verification" in e else "done" if e.get("done") else "?" for e in events]
        self.assertEqual(kinds[-2:], ["done", "verification"])
        self.assertTrue(events[-2]["verifying"], "the client is told a check follows")
        self.assertTrue(events[-1]["done"], "the last event of a stream is always done")
        report = events[-1]["verification"]
        self.assertEqual([c["verdict"] for c in report["claims"]], ["supported", "supported", "unsupported"])
        self.assertEqual(report["claims"][0]["evidence"]["document_id"], str(self.document.id))
        self.assertEqual(report["claims"][0]["evidence"]["page_number"], 1)
        # The updated message rides along, and is what was stored.
        answer = events[-1]["answer"]
        self.assertEqual(answer["metadata"]["verification"]["score"], report["score"])
        message = Message.objects.get(pk=answer["id"])
        self.assertAlmostEqual(message.grounding_score, report["score"])
        self.assertEqual(message.metadata["verification"]["flagged"], 1)
        self.assertNotIn("strict", message.metadata)
        # The question is billed once; the check adds no second question.
        self.assertEqual(UsageEvent.objects.filter(event_type=UsageEvent.EventType.CHAT_QUESTION).count(), 1)

    def test_the_offline_fallback_answer_is_checked_too(self):
        events = _events(self.ask_stream())
        report = events[-1]["verification"]
        self.assertEqual(report["judge"], "lexical")
        self.assertGreater(report["checked"], 0)
        self.assertEqual(report["flagged"], 0, "the fallback quotes the material")

    def test_the_non_streaming_answer_carries_the_check(self):
        with mock.patch.object(GeminiClient, "generate_with_usage", return_value=(ANSWER, 10, 20)):
            response = self.ask()
        self.assertEqual(response.status_code, 200, response.data)
        report = response.data["answer"]["metadata"]["verification"]
        self.assertEqual(report["flagged"], 1)
        self.assertIsNotNone(Message.objects.get(pk=response.data["answer"]["id"]).grounding_score)

    def test_strict_mode_is_a_chat_setting(self):
        url = reverse("api:chat-detail", args=[str(self.session.id)])
        response = self.client.patch(url, {"strict_mode": True}, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertTrue(response.data["strict_mode"])
        self.session.refresh_from_db()
        self.assertTrue(self.session.strict_mode)
        self.assertTrue(self.client.get(url).data["strict_mode"])

    def test_strict_mode_drops_unsupported_sentences_without_a_model(self):
        self.session.strict_mode = True
        self.session.save(update_fields=["strict_mode"])
        with mock.patch.object(GeminiClient, "generate_stream", _fake_stream(ANSWER)):
            events = _events(self.ask_stream())
        answer = events[-1]["answer"]
        self.assertNotIn("Transformers", answer["content"])
        self.assertIn("Vector databases store embeddings", answer["content"])
        self.assertEqual(events[-1]["strict"]["method"], "filtered")
        self.assertEqual(events[-1]["strict"]["removed"], 1)
        message = Message.objects.get(pk=answer["id"])
        self.assertEqual(message.content, answer["content"])
        self.assertEqual(message.metadata["strict"]["original"].strip(), ANSWER)
        self.assertEqual(message.grounding_score, 1.0)

    def test_strict_mode_on_the_non_streaming_answer(self):
        self.session.strict_mode = True
        self.session.save(update_fields=["strict_mode"])
        with mock.patch.object(GeminiClient, "generate_with_usage", return_value=(ANSWER, 10, 20)):
            response = self.ask()
        self.assertNotIn("Transformers", response.data["answer"]["content"])
        self.assertEqual(response.data["answer"]["metadata"]["strict"]["method"], "filtered")

    def test_strict_mode_with_nothing_supported_reports_not_found(self):
        self.session.strict_mode = True
        self.session.save(update_fields=["strict_mode"])
        outside = "Transformers were invented in 2017 by researchers at Google."
        with mock.patch.object(GeminiClient, "generate_stream", _fake_stream(outside)):
            events = _events(self.ask_stream())
        answer = events[-1]["answer"]
        self.assertEqual(answer["answer_status"], Message.AnswerStatus.NOT_FOUND)
        self.assertNotIn("Transformers", answer["content"])
        self.assertTrue(events[-1]["not_found"])

    def test_refusals_and_hints_are_not_checked(self):
        events = _events(self.ask_stream("What is the boiling point of mercury on Venus?"))
        self.assertFalse(events[-1]["verifying"])
        self.assertNotIn("verification", events[-1])
        self.session.answer_style = ChatSession.AnswerStyle.HINT
        self.session.save(update_fields=["answer_style"])
        events = _events(self.ask_stream())
        self.assertFalse(events[-1].get("verifying"))
        self.assertNotIn("verification", Message.objects.filter(role="assistant").latest("created_at").metadata)

    def test_a_crashing_check_still_delivers_the_answer(self):
        with mock.patch("apps.ai_engine.verification.verify_answer", side_effect=RuntimeError("boom")):
            events = _events(self.ask_stream())
        self.assertTrue(events[-2]["done"])
        self.assertIsNone(events[-1]["verification"])
        self.assertIn("answer", events[-1])


class ProviderEndpointTests(APITestCase):
    def test_reports_the_offline_fallback_without_secrets(self):
        response = self.client.get(reverse("api:ai-provider"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["provider"], "fallback")
        self.assertTrue(response.data["offline"])
        self.assertEqual(response.data["model"], "")

    @override_settings(OPENROUTER_API_KEY="secret-test-key", OPENROUTER_MODELS=["nvidia/nemotron-3-ultra-550b-a55b:free"])
    def test_reports_the_openrouter_model_label(self):
        response = self.client.get(reverse("api:ai-provider"))
        self.assertEqual((response.data["provider"], response.data["label"]), ("openrouter", "nemotron-3-ultra (free)"))
        self.assertNotIn("secret-test-key", json.dumps(response.data))

    def test_requires_authentication(self):
        self.client.force_authenticate(None)
        self.assertIn(self.client.get(reverse("api:ai-provider")).status_code, (401, 403))


class StaffGroundingMetricTests(APITestCase):
    def test_overview_reports_the_average_grounding_of_the_last_week(self):
        session = ChatSession.objects.create(user=self.user, course=self.course)
        for score in (1.0, 0.5, None):
            Message.objects.create(session=session, role=Message.Role.ASSISTANT, content="x", grounding_score=score)
        self.user.is_staff = True
        self.user.save(update_fields=["is_staff"])
        response = self.client.get(reverse("api:staff-overview"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["grounding"], {"score_7d": 0.75, "answers_7d": 2})

    def test_overview_is_staff_only(self):
        self.assertEqual(self.client.get(reverse("api:staff-overview")).status_code, 403)
