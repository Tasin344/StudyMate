"""Models of the learner app: concepts, edges, mastery, events, item links."""

from __future__ import annotations

from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.urls import reverse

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


class ConceptModelTests(TestCase):
    def setUp(self):
        self.user = make_user()
        self.course = make_course(self.user)

    def test_key_is_normalised_on_save_and_unique_per_course(self):
        concept = Concept.objects.create(course=self.course, name="The Light Reactions")
        self.assertEqual(concept.key, "light reaction")
        with self.assertRaises(IntegrityError), transaction.atomic():
            Concept.objects.create(course=self.course, name="light reaction")
        other = make_course(self.user, code="BIO 102")
        Concept.objects.create(course=other, name="Light reactions")  # another course is fine

    def test_edge_rejects_self_loops_and_duplicates(self):
        a = Concept.objects.create(course=self.course, name="Light reactions")
        b = Concept.objects.create(course=self.course, name="Calvin cycle")
        ConceptEdge.objects.create(course=self.course, prerequisite=a, dependent=b, weight=0.8)
        with self.assertRaises(IntegrityError), transaction.atomic():
            ConceptEdge.objects.create(course=self.course, prerequisite=a, dependent=b)
        with self.assertRaises(IntegrityError), transaction.atomic():
            ConceptEdge.objects.create(course=self.course, prerequisite=a, dependent=a)

    def test_items_link_to_concepts_through_learner_tables(self):
        concept = Concept.objects.create(course=self.course, name="Calvin cycle")
        _, questions = make_quiz(self.course, CALVIN_QUESTIONS[:1])
        _, cards = make_deck(self.course, [("Calvin cycle?", "Makes sugar", "")])
        QuestionConcept.objects.create(question=questions[0], concept=concept, weight=0.9, method="term")
        FlashcardConcept.objects.create(flashcard=cards[0], concept=concept, weight=1.0, method="term")
        self.assertEqual(list(questions[0].concepts.all()), [concept])
        self.assertEqual(list(cards[0].concepts.all()), [concept])
        self.assertEqual(concept.questions.count(), 1)

    def test_mastery_is_unique_per_user_and_concept(self):
        concept = Concept.objects.create(course=self.course, name="Calvin cycle")
        ConceptMastery.objects.create(user=self.user, concept=concept, course=self.course, probability=0.3)
        with self.assertRaises(IntegrityError), transaction.atomic():
            ConceptMastery.objects.create(user=self.user, concept=concept, course=self.course)

    def test_deleting_a_course_removes_its_learner_rows(self):
        concept = Concept.objects.create(course=self.course, name="Calvin cycle")
        ConceptMastery.objects.create(user=self.user, concept=concept, course=self.course)
        MasteryEvent.objects.create(
            user=self.user, concept=concept, course=self.course, source="quiz", score=1.0,
            p_before=0.2, p_after=0.5,
        )
        ConceptMap.objects.create(course=self.course)
        self.course.delete()
        self.assertFalse(Concept.objects.exists())
        self.assertFalse(MasteryEvent.objects.exists())
        self.assertFalse(ConceptMap.objects.exists())


class LearnerAdminTests(TestCase):
    def test_every_learner_changelist_and_change_page_renders(self):
        root = get_user_model().objects.create_superuser("root", "root@example.com", "x-Strong-pass-123")
        user = make_user()
        course = make_course(user)
        document = make_document(course)
        a = Concept.objects.create(course=course, name="Light reactions", source_document=document, source_page=2)
        b = Concept.objects.create(course=course, name="Calvin cycle")
        ConceptEdge.objects.create(course=course, prerequisite=a, dependent=b)
        ConceptMastery.objects.create(user=user, concept=a, course=course)
        MasteryEvent.objects.create(user=user, concept=a, course=course, source="quiz", score=0.0)
        _, questions = make_quiz(course, CALVIN_QUESTIONS[:1])
        _, cards = make_deck(course, [("Front", "Back", "")])
        QuestionConcept.objects.create(question=questions[0], concept=b)
        FlashcardConcept.objects.create(flashcard=cards[0], concept=b)
        ConceptMap.objects.create(course=course)
        DocumentExtraction.objects.create(document=document, method="heuristic", payload={"concepts": []})
        self.client.force_login(root)
        for model in (Concept, ConceptEdge, ConceptMastery, MasteryEvent, QuestionConcept, FlashcardConcept,
                      ConceptMap, DocumentExtraction):
            info = (model._meta.app_label, model._meta.model_name)
            with self.subTest(model=model.__name__):
                self.assertEqual(self.client.get(reverse("admin:%s_%s_changelist" % info)).status_code, 200)
                self.assertEqual(self.client.get(reverse("admin:%s_%s_changelist" % info) + "?q=calvin").status_code, 200)
                obj = model.objects.first()
                self.assertEqual(self.client.get(reverse("admin:%s_%s_change" % info, args=[obj.pk])).status_code, 200)
