"""Tests for Bengali-script material in the deterministic quiz fallback."""

from __future__ import annotations

import re

from django.test import SimpleTestCase

from apps.ai_engine.quiz_fallback import BLANK, build_quiz

HANDOUT = (
    "কোষ বিভাজন\n\n"
    "মাইটোসিস হলো কোষ বিভাজনের একটি প্রক্রিয়া যেখানে একটি মাতৃকোষ থেকে দুটি একই রকম অপত্য কোষ তৈরি হয়। "
    "মিয়োসিস হলো জনন কোষ তৈরির বিভাজন যেখানে ক্রোমোজোমের সংখ্যা অর্ধেক হয়ে যায়। "
    "ক্রোমোজোম হলো নিউক্লিয়াসে থাকা সুতার মতো গঠন যা বংশগতির তথ্য বহন করে। "
    "প্রোফেজ হলো মাইটোসিসের প্রথম ধাপ যেখানে ক্রোমোজোমগুলো ঘন ও দৃশ্যমান হয়। "
    "মেটাফেজ ধাপে ক্রোমোজোমগুলো কোষের বিষুবীয় তলে সারিবদ্ধ হয়ে থাকে। "
    "যে প্রক্রিয়ায় সাইটোপ্লাজম দুই ভাগে ভাগ হয়ে যায় তাকে সাইটোকাইনেসিস বলে। "
    "ডিএনএ (DNA) ক্রোমোজোমের প্রধান উপাদান এবং এতে জিনের তথ্য সংরক্ষিত থাকে।"
)
SENTENCES = [s.strip() for s in re.split(r"(?<=।)\s+", HANDOUT.split("\n\n", 1)[1]) if s.strip()]
CONTEXTS = [{"text": HANDOUT, "document_title": "কোষ বিভাজন", "page_label": "Section", "page_number": 2}]
ENGLISH = [{
    "text": (
        "Photosynthesis is the process plants use to turn light energy into chemical energy. "
        "Chlorophyll is a green pigment that absorbs light energy in the chloroplast. "
        "The Calvin cycle uses ATP and NADPH to fix carbon dioxide into sugar. "
        "The light reactions split water and release oxygen as a by-product of photosynthesis. "
        "Glucose is a sugar made by the Calvin cycle and stored as starch in many plants."
    ),
    "document_title": "Slides", "page_label": "Slide", "page_number": 1,
}]


def bengali(text: str) -> bool:
    letters = [c for c in text if c.isalpha() or "\u0980" <= c <= "\u09ff"]
    return sum(1 for c in letters if "\u0980" <= c <= "\u09ff") > len(letters) / 2


class BengaliQuizTests(SimpleTestCase):
    def quiz(self, count=7, mix=None, contexts=CONTEXTS):
        return build_quiz(contexts, count=count, mix=mix)["questions"]

    def test_true_false_and_short_answer_from_bengali_sentences(self):
        questions = self.quiz(count=6, mix={"true_false": 4, "short_answer": 2})
        kinds = [q["question_type"] for q in questions]
        self.assertEqual(kinds.count("true_false"), 4)
        self.assertEqual(kinds.count("short_answer"), 2)
        for question in questions:
            self.assertTrue(bengali(question["question"]), question["question"])
            self.assertEqual(question["source_page"], 2)

    def test_true_statements_are_real_sentences_and_false_ones_swap_a_key_term(self):
        questions = [q for q in self.quiz(count=6, mix={"true_false": 6}) if q["question_type"] == "true_false"]
        self.assertTrue(any(q["correct_index"] == 1 for q in questions), "some statements are false")
        self.assertTrue(any(q["correct_index"] == 0 for q in questions), "some statements are true")
        terms = {"মাইটোসিস", "মিয়োসিস", "ক্রোমোজোম", "প্রোফেজ", "সাইটোকাইনেসিস", "ডিএনএ"}
        for question in questions:
            self.assertEqual(question["options"], ["True", "False"])
            if question["correct_index"] == 0:
                self.assertIn(question["question"], SENTENCES)
                self.assertIn("সত্য", question["explanation"])
            else:
                self.assertNotIn(question["question"], SENTENCES)
                original = next(s for s in SENTENCES if s in question["explanation"])
                swapped = [t for t in terms if t in question["question"] and t not in original]
                self.assertTrue(swapped, f"a key term was swapped in: {question['question']}")
                self.assertIn("মিথ্যা", question["explanation"])

    def test_short_answers_ask_about_a_defined_term_with_a_model_answer_and_rubric(self):
        questions = [q for q in self.quiz(count=3, mix={"short_answer": 3}) if q["question_type"] == "short_answer"]
        self.assertEqual(len(questions), 3)
        for question in questions:
            self.assertIn(question["answer_text"], SENTENCES)
            self.assertGreaterEqual(len(question["rubric"]), 2)
            self.assertTrue(question["topic"] and question["topic"] in question["question"])
            self.assertTrue(question["question"].endswith(("।", "?")))

    def test_multiple_choice_blanks_a_term_with_four_distinct_options(self):
        questions = self.quiz(count=4)
        choices = [q for q in questions if q["question_type"] == "mcq"]
        self.assertTrue(choices)
        for question in choices:
            self.assertIn(BLANK, question["question"])
            self.assertEqual(len(set(question["options"])), 4)
            answer = question["options"][question["correct_index"]]
            self.assertIn(question["question"].replace(BLANK, answer), SENTENCES)

    def test_no_junk_from_function_words_or_headings(self):
        for question in self.quiz(count=10, mix={"true_false": 4, "short_answer": 3}):
            self.assertNotEqual(question["question"].strip(), "কোষ বিভাজন")
            for word in ("হলো", "এবং", "যেখানে", "হয়"):
                self.assertNotEqual(question.get("topic"), word)
                if question["question_type"] == "mcq":
                    self.assertNotIn(word, question["options"])

    def test_mixed_material_gives_questions_in_both_languages(self):
        questions = self.quiz(count=8, mix={"true_false": 4, "short_answer": 2}, contexts=CONTEXTS + ENGLISH)
        self.assertTrue(any(bengali(q["question"]) for q in questions))
        self.assertTrue(any(not bengali(q["question"]) for q in questions))
        for question in questions:
            if not bengali(question["question"]):
                self.assertFalse(re.search("[\u0980-\u09ff]", question["question"]), "no Bangla in English stems")

    def test_the_same_material_gives_the_same_quiz(self):
        self.assertEqual(self.quiz(count=6, mix={"true_false": 3}), self.quiz(count=6, mix={"true_false": 3}))
