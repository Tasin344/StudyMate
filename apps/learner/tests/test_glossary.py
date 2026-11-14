"""The bilingual course glossary: cards written by the model, cached per definition, and its API."""

from __future__ import annotations

from unittest import mock

from django.test import TestCase, override_settings
from django.urls import reverse
from rest_framework.test import APIClient

from apps.learner import glossary
from apps.learner.models import Concept, GlossaryEntry

from .factories import make_course, make_user


class FakeClient:
    """Answers the glossary prompt with a card for every term it lists."""

    use_fallback = False
    active_model = "openrouter/free"

    def __init__(self):
        self.calls = []

    def generate_structured(self, prompt, *, pydantic_model, **kwargs):
        self.calls.append(prompt)
        lines = [line for line in prompt.splitlines() if line[:1].isdigit() and ". " in line]
        return pydantic_model(entries=[
            {"n": int(line.split(".", 1)[0]), "bangla": f"বাংলা {line.split('. ', 1)[1].split(':')[0]}",
             "explanation": "এটি একটি গুরুত্বপূর্ণ ধারণা।"}
            for line in lines
        ])


def concept(course, name, description="", order=0):
    return Concept.objects.create(course=course, name=name, description=description, order=order)


class BuildGlossaryTests(TestCase):
    def setUp(self):
        self.user = make_user()
        self.course = make_course(self.user)
        self.light = concept(self.course, "Light reactions", "The first stage of photosynthesis.", 1)
        self.calvin = concept(self.course, "Calvin cycle", "The second stage; fixes carbon dioxide.", 2)
        self.client_ = FakeClient()

    def build(self, **kwargs):
        with mock.patch.object(glossary, "_client_for", return_value=self.client_):
            return glossary.build_glossary(self.course, **kwargs)

    def test_cards_are_written_in_one_batch(self):
        result = self.build()
        self.assertEqual(result["written"], 2)
        self.assertEqual(len(self.client_.calls), 1)
        entry = GlossaryEntry.objects.get(concept=self.light)
        self.assertEqual(entry.term_en, "Light reactions")
        self.assertEqual(entry.term_bn, "বাংলা Light reactions")
        self.assertEqual(entry.explanation_bn, "এটি একটি গুরুত্বপূর্ণ ধারণা।")
        self.assertEqual(entry.model_name, "openrouter/free")
        # The definitions travel inside the protected material block.
        self.assertIn("The first stage of photosynthesis.", self.client_.calls[0])
        self.assertIn("<<<", self.client_.calls[0])

    def test_an_unchanged_map_costs_no_model_call(self):
        self.build()
        result = self.build()
        self.assertEqual(result["stale"], 0)
        self.assertEqual(len(self.client_.calls), 1)

    def test_only_changed_concepts_are_rewritten(self):
        self.build()
        self.calvin.description = "Uses ATP and NADPH to make sugar."
        self.calvin.save()
        result = self.build()
        self.assertEqual(result["stale"], 1)
        self.assertNotIn("Light reactions", self.client_.calls[1])

    def test_batches_respect_the_setting(self):
        with override_settings(BILINGUAL_GLOSSARY_BATCH=1):
            self.build()
        self.assertEqual(len(self.client_.calls), 2)

    def test_without_a_model_nothing_is_written(self):
        with mock.patch.object(glossary, "_client_for", return_value=None):
            result = glossary.build_glossary(self.course)
        self.assertEqual(result["written"], 0)
        self.assertFalse(GlossaryEntry.objects.exists())

    def test_the_feature_can_be_switched_off(self):
        with override_settings(BILINGUAL_GLOSSARY_LLM=False):
            self.assertIsNone(glossary._client_for(self.user))

    def test_a_reply_from_the_local_fallback_is_discarded(self):
        self.client_.use_fallback = True
        result = self.build()
        self.assertEqual(result["written"], 0)

    def test_the_task_runs_after_a_concept_map_build(self):
        from apps.learner import tasks

        with mock.patch.object(tasks, "queue_glossary") as queued, \
                mock.patch("apps.learner.extraction.build_concept_map") as build:
            build.return_value = mock.Mock(concepts=2, edges=1, method="heuristic")
            tasks.build_concept_map_task(str(self.course.pk))
        queued.assert_called_once_with(str(self.course.pk))

    def test_translation_map_finds_inflected_bangla_terms(self):
        GlossaryEntry.objects.create(concept=self.light, course=self.course, term_en="Light reactions",
                                     term_bn="আলোক বিক্রিয়া", source_hash=glossary.source_hash(self.light))
        mapping = glossary.translation_map(self.course.pk)
        self.assertEqual(mapping["আলোক বিক্রিয়া"], "Light reactions")
        from apps.ai_engine.language import Lexicon, fallback_translate

        self.assertEqual(fallback_translate("আলোক বিক্রিয়ায় কী হয়?", Lexicon(glossary=mapping)), "Light reactions")


class GlossaryApiTests(TestCase):
    def setUp(self):
        self.user = make_user()
        self.course = make_course(self.user)
        self.light = concept(self.course, "Light reactions", "The first stage of photosynthesis.")
        self.api = APIClient()
        self.api.force_authenticate(self.user)
        self.url = reverse("api:learner-glossary")

    def test_english_definitions_until_the_cards_are_written(self):
        response = self.api.get(self.url, {"course": str(self.course.pk)})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["status"], "english")
        term = response.data["terms"][0]
        self.assertEqual(term["term"], "Light reactions")
        self.assertEqual(term["definition"], "The first stage of photosynthesis.")
        self.assertEqual(term["term_bn"], "")

    def test_cards_are_returned_while_their_definition_is_current(self):
        entry = GlossaryEntry.objects.create(
            concept=self.light, course=self.course, term_en="Light reactions", term_bn="আলোক বিক্রিয়া",
            explanation_bn="সালোকসংশ্লেষণের প্রথম ধাপ।", source_hash=glossary.source_hash(self.light),
        )
        response = self.api.get(self.url, {"course": str(self.course.pk)})
        self.assertEqual(response.data["status"], "complete")
        self.assertEqual(response.data["terms"][0]["term_bn"], "আলোক বিক্রিয়া")
        self.light.description = "Changed."
        self.light.save()
        response = self.api.get(self.url, {"course": str(self.course.pk)})
        self.assertEqual(response.data["terms"][0]["term_bn"], "", "an outdated card is not shown")
        self.assertTrue(GlossaryEntry.objects.filter(pk=entry.pk).exists())

    def test_only_the_owner_sees_the_glossary(self):
        other = make_user("other")
        self.api.force_authenticate(other)
        self.assertEqual(self.api.get(self.url, {"course": str(self.course.pk)}).status_code, 404)
        self.assertEqual(self.api.get(self.url).status_code, 400)
        self.api.force_authenticate(None)
        self.assertIn(self.api.get(self.url, {"course": str(self.course.pk)}).status_code, (401, 403))


class BuildGlossaryCommandTests(TestCase):
    """``manage.py build_glossary``: write a course's cards on demand (e.g. after a quota reset)."""

    def setUp(self):
        self.user = make_user()
        self.course = make_course(self.user)
        concept(self.course, "Light reactions", "The first stage of photosynthesis.", 1)
        concept(self.course, "Calvin cycle", "The second stage; fixes carbon dioxide.", 2)
        self.client_ = FakeClient()

    def run_command(self, *args):
        from io import StringIO

        from django.core.management import call_command

        out = StringIO()
        with mock.patch.object(glossary, "_client_for", return_value=self.client_) as client_for:
            call_command("build_glossary", *args, stdout=out)
        return out.getvalue(), client_for

    def test_dry_run_counts_the_model_calls_without_making_one(self):
        out, client_for = self.run_command("--course", str(self.course.pk), "--dry-run", "--batch", "1")
        self.assertIn("2 of 2 card(s) to write in 2 model call(s)", out)
        client_for.assert_not_called()
        self.assertFalse(GlossaryEntry.objects.exists())

    def test_writes_the_cards_in_batches_of_the_given_size(self):
        out, _ = self.run_command("--course", str(self.course.pk), "--batch", "1")
        self.assertEqual(len(self.client_.calls), 2)
        self.assertEqual(GlossaryEntry.objects.filter(course=self.course).count(), 2)
        self.assertIn("2 card(s) written", out)

    def test_an_up_to_date_glossary_costs_nothing(self):
        self.run_command("--course", str(self.course.pk))
        out, _ = self.run_command("--course", str(self.course.pk), "--dry-run")
        self.assertIn("0 of 2 card(s) to write in 0 model call(s)", out)

    def test_an_unknown_course_is_an_error(self):
        from django.core.management.base import CommandError

        with self.assertRaises(CommandError):
            self.run_command("--course", "00000000-0000-0000-0000-000000000000")
