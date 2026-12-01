"""A concept map rebuilt after its document was re-read carries the history of garbled names over.

Seen live: a Bangla maths paper was first read from a broken text layer ("লগািরদম", "ভক্টর",
"ডােমন"). After the document was re-read correctly the rebuilt map had both "লগািরদম" and
"লগারিদম": the old names were kept because the student had practised them (their quiz history
hangs on them). The same word with its vowel signs out of place is the same concept - its
history moves to the corrected name and the garbled one goes.
"""

from __future__ import annotations

from unittest import mock

from django.test import TestCase

from apps.learner import extraction
from apps.learner.extraction import build_concept_map, same_bangla_word
from apps.learner.models import Concept, ConceptMastery, MasteryEvent

from .factories import make_course, make_document, make_user

PAGES = [
    "লগারিদম হলো সূচকের বিপরীত প্রক্রিয়া। লগারিদম ব্যবহার করে বড় গুণফল যোগফলে পরিণত হয়। "
    "লগারিদম এর ভিত্তি এক ছাড়া যেকোনো ধনাত্মক সংখ্যা।",
    "ভেক্টর এর মান ও দিক দুটোই আছে। অবস্থান ভেক্টর মূলবিন্দু থেকে একটি বিন্দুর ভেক্টর। "
    "ভেক্টর যোগ ত্রিভুজ সূত্রে হয়। অবস্থান ভেক্টর দিয়ে মধ্যবিন্দু নির্ণয় করা যায়। "
    "ফাংশনের রেঞ্জ নির্ণয় করো। বহুপদী রাশি।",
]


class SameBanglaWordTests(TestCase):
    def test_vowel_signs_out_of_place_are_the_same_word(self):
        for garbled, clean in (("লগািরদম", "লগারিদম"), ("ভক্টর", "ভেক্টর"), ("ডােমন", "ডোমেন"),
                               ("অব ান ভক্টর", "অবস্থান ভেক্টর"), ("বহুপদ", "বহুপদী")):
            self.assertTrue(same_bangla_word(garbled, clean), (garbled, clean))

    def test_different_words_are_not(self):
        for a, b in (("ভেক্টর", "ফাংশন"), ("সূচক", "লগারিদম"), ("অবস্থান ভেক্টর", "ভেক্টর"),
                     ("Ribosome", "Ribosomes"), ("রঞ্জ", "রঞ্জক পদার্থ")):
            self.assertFalse(same_bangla_word(a, b), (a, b))


class GarbledHistoryMovesTests(TestCase):
    def setUp(self):
        self.user = make_user("bn_reader")
        self.course = make_course(self.user, code="MATH 1", title="Higher maths")
        self.document = make_document(self.course, title="বীজগণিত", pages=list(enumerate(PAGES, start=1)),
                                      key_terms=["লগারিদম", "ভেক্টর", "অবস্থান ভেক্টর"])

    def test_the_history_of_a_garbled_name_moves_to_the_corrected_concept(self):
        garbled = Concept.objects.create(course=self.course, name="লগািরদম", key="লগািরদম")
        MasteryEvent.objects.create(user=self.user, concept=garbled, course=self.course, source="quiz", score=1)
        MasteryEvent.objects.create(user=self.user, concept=garbled, course=self.course, source="quiz", score=0)
        with mock.patch.object(extraction, "_llm_available", return_value=None):
            build_concept_map(self.course)
        names = set(Concept.objects.filter(course=self.course).values_list("name", flat=True))
        self.assertIn("লগারিদম", names)
        self.assertNotIn("লগািরদম", names)
        clean = Concept.objects.get(course=self.course, name="লগারিদম")
        self.assertEqual(MasteryEvent.objects.filter(concept=clean, user=self.user).count(), 2)
        mastery = ConceptMastery.objects.get(user=self.user, concept=clean)
        self.assertEqual(mastery.evidence_count, 2)

    def test_a_name_inside_a_longer_word_is_still_garbled(self):
        # "বহুপদ" is part of "বহুপদী" in the text - not a word of the text.
        garbled = Concept.objects.create(course=self.course, name="ভক্টর", key="ভক্টর")
        MasteryEvent.objects.create(user=self.user, concept=garbled, course=self.course, source="quiz", score=1)
        Concept.objects.create(course=self.course, name="লগা", key="লগা")  # never practised: just goes
        with mock.patch.object(extraction, "_llm_available", return_value=None):
            build_concept_map(self.course)
        self.assertFalse(Concept.objects.filter(pk=garbled.pk).exists())
        self.assertEqual(MasteryEvent.objects.get(user=self.user).concept.name, "ভেক্টর")

    def test_a_garbled_name_without_a_twin_takes_the_word_from_the_text(self):
        garbled = Concept.objects.create(course=self.course, name="রঞ্জ", key="রঞ্জ")
        MasteryEvent.objects.create(user=self.user, concept=garbled, course=self.course, source="quiz", score=1)
        with mock.patch.object(extraction, "_llm_available", return_value=None):
            build_concept_map(self.course)
        garbled.refresh_from_db()
        self.assertEqual(garbled.name, "রেঞ্জ")  # the same concept (its history stays), its name read again

    def test_a_practised_concept_with_no_corrected_twin_stays(self):
        kept = Concept.objects.create(course=self.course, name="জ্যামিতি", key="জ্যামিতি")  # not in the text
        MasteryEvent.objects.create(user=self.user, concept=kept, course=self.course, source="quiz", score=1)
        with mock.patch.object(extraction, "_llm_available", return_value=None):
            build_concept_map(self.course)
        self.assertTrue(Concept.objects.filter(pk=kept.pk).exists())
