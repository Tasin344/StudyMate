"""Bangla interface: the language preference and the tutor's answer language."""
from __future__ import annotations

from unittest import mock

from django.urls import reverse

from apps.ai_engine import prompts
from apps.api.tests import APITestCase
from apps.chat.models import ChatSession


class TutorLanguageInstructionTests(APITestCase):
    def test_bangla_instruction_is_in_the_system_prompt(self):
        system = prompts.build_tutor_system_prompt("simple", "bn", nonce="n1")
        self.assertIn("বাংলা", system)
        # Technical terms may stay English and the citation markers must survive.
        self.assertIn("technical terms", system)
        self.assertIn("[1]", system.split("Answer style:")[-1])

    def test_english_prompt_has_no_bangla_instruction(self):
        system = prompts.build_tutor_system_prompt("simple", "en", nonce="n1")
        self.assertIn("Answer in English.", system)
        self.assertNotIn("বাংলা", system)


class BanglaUserTutorTests(APITestCase):
    def setUp(self):
        super().setUp()
        self.user.preferred_language = "bn"
        self.user.save(update_fields=["preferred_language"])

    def test_a_new_chat_follows_the_users_language(self):
        response = self.client.post(reverse("api:chat-list"), {"course": str(self.course.id), "title": "রিভিশন"})
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(ChatSession.objects.get(pk=response.data["id"]).language, "bn")

    def test_an_explicit_chat_language_still_wins(self):
        response = self.client.post(reverse("api:chat-list"), {"course": str(self.course.id), "language": "en"})
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(ChatSession.objects.get(pk=response.data["id"]).language, "en")

    def test_the_tutor_gets_the_bangla_instruction_for_a_bn_user(self):
        self.upload_document()
        created = self.client.post(reverse("api:chat-list"), {"course": str(self.course.id)})
        self.assertEqual(created.status_code, 201, created.data)
        with mock.patch(
            "apps.ai_engine.rag.build_tutor_system_prompt", wraps=prompts.build_tutor_system_prompt
        ) as build:
            response = self.client.post(
                reverse("api:chat-ask", args=[created.data["id"]]),
                {"question": "What do vector databases store embeddings for?", "course": str(self.course.id)},
            )
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["answer"]["language"], "bn")
        self.assertTrue(build.called)
        self.assertEqual(build.call_args.args[1], "bn")
        self.assertIn("বাংলা", prompts.build_tutor_system_prompt(*build.call_args.args, **build.call_args.kwargs))


class PreferredLanguageProfileTests(APITestCase):
    def test_profile_accepts_bangla(self):
        response = self.client.patch(reverse("api:profile"), {"preferred_language": "bn"}, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        self.user.refresh_from_db()
        self.assertEqual(self.user.preferred_language, "bn")

    def test_profile_rejects_unknown_languages(self):
        response = self.client.patch(reverse("api:profile"), {"preferred_language": "fr"}, format="json")
        self.assertEqual(response.status_code, 400)
        self.user.refresh_from_db()
        self.assertEqual(self.user.preferred_language, "en")
