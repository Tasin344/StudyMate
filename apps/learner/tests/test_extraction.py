"""Concept extraction, merging, the acyclic graph and linking items to concepts."""

from __future__ import annotations

from io import StringIO
from unittest import mock

from django.core.management import call_command
from django.test import TestCase, override_settings

from apps.learner import extraction
from apps.learner.extraction import ConceptMapOutput, break_cycles, build_concept_map, heuristic_extract
from apps.learner.models import (
    Concept,
    ConceptEdge,
    ConceptMap,
    ConceptMastery,
    DocumentExtraction,
    FlashcardConcept,
    MasteryEvent,
    QuestionConcept,
)

from .factories import CALVIN_QUESTIONS, make_course, make_deck, make_document, make_quiz, make_user


def names(course):
    return {c.key for c in Concept.objects.filter(course=course)}


def edge_pairs(course):
    return {(e.prerequisite.key, e.dependent.key) for e in ConceptEdge.objects.filter(course=course).select_related(
        "prerequisite", "dependent")}


class HeuristicExtractionTests(TestCase):
    def setUp(self):
        self.user = make_user()
        self.course = make_course(self.user)
        self.document = make_document(self.course)

    def test_definitions_key_terms_and_pages_are_extracted(self):
        payload = heuristic_extract(self.document)
        by_key = {c["key"]: c for c in payload["concepts"]}
        for key in ("calvin cycle", "light reaction", "chlorophyll", "photosynthesis", "atp", "carbon fixation"):
            self.assertIn(key, by_key)
        self.assertIn("green pigment", by_key["chlorophyll"]["definition"])
        self.assertEqual(by_key["calvin cycle"]["page"], 3)
        self.assertEqual(by_key["light reaction"]["page"], 2)

    def test_build_creates_the_map_with_cue_prerequisites(self):
        result = build_concept_map(self.course)
        self.assertEqual(result.method, "heuristic")
        concepts = names(self.course)
        self.assertIn("calvin cycle", concepts)
        pairs = edge_pairs(self.course)
        # "The Calvin cycle builds on the light reactions"
        self.assertIn(("light reaction", "calvin cycle"), pairs)
        # "The light reactions require chlorophyll and light energy"
        self.assertIn(("chlorophyll", "light reaction"), pairs)
        self.assertIn(("light energy", "light reaction"), pairs)
        # "Photosynthesis depends on the light reactions and the Calvin cycle"
        self.assertIn(("calvin cycle", "photosynthesis"), pairs)
        edge = ConceptEdge.objects.get(prerequisite__key="light reaction", dependent__key="calvin cycle")
        self.assertIn("builds on", edge.evidence)
        self.assertGreaterEqual(edge.weight, 0.7)
        state = ConceptMap.objects.get(course=self.course)
        self.assertEqual(state.status, ConceptMap.Status.READY)
        self.assertEqual(state.concept_count, len(concepts))
        self.assertTrue(DocumentExtraction.objects.filter(document=self.document, method="heuristic").exists())

    def test_rebuild_is_idempotent_and_keeps_mastery(self):
        build_concept_map(self.course)
        calvin = Concept.objects.get(course=self.course, key="calvin cycle")
        ConceptMastery.objects.create(user=self.user, concept=calvin, course=self.course, probability=0.7)
        before = (names(self.course), edge_pairs(self.course))
        build_concept_map(self.course)
        self.assertEqual((names(self.course), edge_pairs(self.course)), before)
        self.assertEqual(Concept.objects.get(course=self.course, key="calvin cycle").pk, calvin.pk)
        self.assertEqual(ConceptMastery.objects.get(concept=calvin).probability, 0.7)

    def test_merges_plurals_and_acronyms_across_documents(self):
        make_document(self.course, title="Energy handout", key_terms=["Calvin cycles"], pages=[
            (1, "Adenosine triphosphate (ATP) stores energy. The Calvin cycles run in the stroma."),
        ])
        build_concept_map(self.course)
        keys = names(self.course)
        self.assertIn("calvin cycle", keys)
        self.assertNotIn("calvin cycles", keys)
        atp = Concept.objects.get(course=self.course, key="atp")
        self.assertIn("adenosine triphosphate", atp.aliases)
        self.assertNotIn("adenosine triphosphate", keys)

    @override_settings(LEARNER_MAX_CONCEPTS=4)
    def test_the_map_is_capped(self):
        build_concept_map(self.course)
        self.assertLessEqual(Concept.objects.filter(course=self.course).count(), 4)

    def test_stale_concepts_without_history_are_removed(self):
        build_concept_map(self.course)
        stale = Concept.objects.create(course=self.course, name="Mitochondria")
        practised = Concept.objects.create(course=self.course, name="Ribosome")
        MasteryEvent.objects.create(user=self.user, concept=practised, course=self.course, source="quiz", score=1)
        build_concept_map(self.course)
        self.assertFalse(Concept.objects.filter(pk=stale.pk).exists())
        self.assertTrue(Concept.objects.filter(pk=practised.pk).exists())

    def test_a_course_without_documents_is_empty(self):
        other = make_course(self.user, code="EMPTY 1")
        result = build_concept_map(other)
        self.assertEqual(result.concepts, 0)
        self.assertEqual(ConceptMap.objects.get(course=other).status, ConceptMap.Status.EMPTY)


class CycleTests(TestCase):
    def test_the_weakest_edge_of_a_cycle_is_dropped(self):
        edges = {("a", "b"): 0.9, ("b", "c"): 0.8, ("c", "a"): 0.3, ("c", "d"): 0.5}
        kept = break_cycles(edges)
        self.assertNotIn(("c", "a"), kept)
        self.assertEqual(set(kept), {("a", "b"), ("b", "c"), ("c", "d")})

    def test_two_way_pairs_keep_the_stronger_direction(self):
        kept = break_cycles({("a", "b"): 0.4, ("b", "a"): 0.7})
        self.assertEqual(set(kept), {("b", "a")})


class FakeClient:
    use_fallback = False
    active_model = "fake-model"

    def __init__(self, output=None, error=None):
        self.output, self.error, self.calls = output, error, 0

    def generate_structured(self, prompt, **kwargs):
        self.calls += 1
        if self.error:
            raise self.error
        return self.output


class LLMExtractionTests(TestCase):
    def setUp(self):
        self.user = make_user()
        self.course = make_course(self.user)
        self.document = make_document(self.course)

    def test_llm_concepts_and_prerequisites_are_used_and_cached(self):
        output = ConceptMapOutput.model_validate({
            "concepts": [
                {"name": "Light reactions", "definition": "Stage one: makes ATP and NADPH.", "page": 2},
                {"name": "Calvin cycle", "definition": "Stage two: fixes carbon into sugar.", "page": 3},
                {"name": "Chlorophyll", "definition": "Green pigment absorbing light.", "page": 1},
            ],
            "prerequisites": [
                {"prerequisite": "Light reactions", "dependent": "Calvin cycle",
                 "evidence": "The Calvin cycle builds on the light reactions", "strength": 0.9},
                {"prerequisite": "Chlorophyll", "dependent": "Light reactions", "evidence": "require chlorophyll"},
                {"prerequisite": "Calvin cycle", "dependent": "Unknown thing", "evidence": "ignored"},
            ],
        })
        client = FakeClient(output)
        with mock.patch.object(extraction, "_client", return_value=client):
            result = build_concept_map(self.course)
            build_concept_map(self.course)  # cached: no second call
        self.assertEqual(client.calls, 1)
        self.assertEqual(result.method, "llm")
        calvin = Concept.objects.get(course=self.course, key="calvin cycle")
        self.assertEqual(calvin.method, "llm")
        self.assertEqual(calvin.description, "Stage two: fixes carbon into sugar.")
        edge = ConceptEdge.objects.get(prerequisite__key="light reaction", dependent__key="calvin cycle")
        self.assertEqual(edge.method, "llm")
        self.assertAlmostEqual(edge.weight, 0.9)
        self.assertEqual(DocumentExtraction.objects.get(document=self.document).model_name, "fake-model")

    def test_a_failing_model_falls_back_to_the_heuristic(self):
        from apps.ai_engine.exceptions import AIEngineError

        with mock.patch.object(extraction, "_client", return_value=FakeClient(error=AIEngineError("429"))):
            result = build_concept_map(self.course)
        self.assertEqual(result.method, "heuristic")
        self.assertIn("calvin cycle", names(self.course))

    def test_the_local_fallback_provider_uses_the_heuristic(self):
        client = FakeClient(error=AssertionError("must not be called"))
        client.use_fallback = True
        with mock.patch.object(extraction, "_client", return_value=client):
            result = build_concept_map(self.course)
        self.assertEqual(result.method, "heuristic")


class LinkingTests(TestCase):
    def setUp(self):
        self.user = make_user()
        self.course = make_course(self.user)
        make_document(self.course)

    def test_questions_and_cards_link_by_topic_term_and_similarity(self):
        _, questions = make_quiz(self.course, CALVIN_QUESTIONS + [
            ("Which stage fixes carbon dioxide into sugar?", ["Second", "First"], 0, "Calvin cycle"),
            ("What happens to RuBP when carbon dioxide is attached?", ["It is fixed", "Nothing"], 0, ""),
        ])
        _, cards = make_deck(self.course, [("What is chlorophyll?", "A green pigment", "")])
        build_concept_map(self.course)
        linked = {q.text: {c.key for c in q.concepts.all()} for q in questions}
        self.assertIn("calvin cycle", linked["What does the Calvin cycle produce?"])
        self.assertIn("light reaction", linked["What do the light reactions split?"])
        self.assertIn("calvin cycle", linked["Which stage fixes carbon dioxide into sugar?"])
        self.assertEqual(
            QuestionConcept.objects.get(question=questions[5], concept__key="calvin cycle").method, "topic")
        self.assertTrue(linked["What happens to RuBP when carbon dioxide is attached?"])
        self.assertEqual({c.key for c in cards[0].concepts.all()}, {"chlorophyll"})
        self.assertEqual(FlashcardConcept.objects.get(flashcard=cards[0]).method, "term")

    def test_the_more_specific_concept_wins_over_its_sub_phrase(self):
        from apps.learner.linking import link_items

        energy = Concept.objects.create(course=self.course, name="Energy", description="Ability to do work.")
        light = Concept.objects.create(course=self.course, name="Light energy", description="Energy of sunlight.")
        _, questions = make_quiz(self.course, [("How is light energy captured?", ["By pigments", "By roots"], 0, "")])
        link_items(self.course)
        self.assertEqual(list(questions[0].concepts.all()), [light])
        self.assertNotIn(energy, questions[0].concepts.all())


class CommandAndTriggerTests(TestCase):
    def setUp(self):
        self.user = make_user()
        self.course = make_course(self.user)
        make_document(self.course)

    def test_build_concept_map_command(self):
        out = StringIO()
        call_command("build_concept_map", "--course", str(self.course.pk), stdout=out)
        self.assertIn("BIO 101", out.getvalue())
        self.assertTrue(Concept.objects.filter(course=self.course).exists())
        other = make_course(self.user, code="CHEM 1")
        make_document(other, title="Chem")
        out = StringIO()
        call_command("build_concept_map", "--all", stdout=out)
        self.assertTrue(Concept.objects.filter(course=other).exists())

    def test_command_requires_a_target(self):
        from django.core.management.base import CommandError

        with self.assertRaises(CommandError):
            call_command("build_concept_map", stdout=StringIO())

    @override_settings(CELERY_USE_BROKER=False, LEARNER_BUILD_IN_THREAD=False)
    def test_processing_a_document_builds_the_map(self):
        from apps.documents.tasks import process_document_task

        document = make_document(make_course(self.user, code="PHY 1"), title="Physics")
        indexed = mock.Mock(page_count=4, chunk_count=4, word_count=100, vector_count=4)
        with mock.patch("apps.documents.services.DocumentIndexer.index_document", return_value=indexed):
            process_document_task(str(document.pk))
        self.assertTrue(Concept.objects.filter(course=document.course).exists())

    @override_settings(CELERY_USE_BROKER=False, LEARNER_BUILD_IN_THREAD=False)
    def test_deleting_a_document_rebuilds_the_map(self):
        build_concept_map(self.course)
        self.assertTrue(Concept.objects.filter(course=self.course).exists())
        with self.captureOnCommitCallbacks(execute=True):
            self.course.documents.all().delete()
        self.assertFalse(Concept.objects.filter(course=self.course).exists())


class RobustnessTests(TestCase):
    def test_a_bare_list_of_concepts_from_the_model_is_accepted(self):
        output = ConceptMapOutput.model_validate([{"name": "Calvin cycle", "definition": "Stage two."}])
        self.assertEqual([c.name for c in output.concepts], ["Calvin cycle"])
        self.assertEqual(output.prerequisites, [])

    def test_curly_possessives_do_not_become_concepts(self):
        user = make_user()
        course = make_course(user)
        document = make_document(course, key_terms=[], pages=[(1, (
            "The student\u2019s dashboard shows progress. The student\u2019s dashboard lists quizzes. "
            "The student\u2019s dashboard is the start page."))])
        keys = {c["key"] for c in heuristic_extract(document)["concepts"]}
        self.assertNotIn("student s", keys)
        self.assertFalse(any(k.endswith(" s") for k in keys))
