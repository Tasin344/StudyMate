"""Tests for the deterministic quiz questions of the local fallback provider.

The fallback (``apps.ai_engine.quiz_fallback``, reached through
``dev_provider.extractive_quiz``) writes the quizzes whenever no Gemini key
is configured, so its questions must read like real quiz questions: whole
sentences, cloze multiple choice with real distractors, honest true/false
statements and short answers with a model answer and rubric.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

from django.conf import settings
from django.test import SimpleTestCase

from apps.ai_engine import dev_provider
from apps.ai_engine.gemini_client import GeminiClient
from apps.ai_engine.prompts import QUIZ_MIX_INSTRUCTIONS, QUIZ_PROMPT, build_context_block
from apps.ai_engine.schemas import QuizOutput

SAMPLE_FILE = Path(settings.BASE_DIR) / "apps" / "accounts" / "sample" / "how-to-study-with-studymate.txt"
BLANK = "______"
ELLIPSIS = "…"

BIOLOGY = """Cell biology
============

Photosynthesis converts light energy into chemical energy stored in glucose.
Chlorophyll is the green pigment that absorbs light for photosynthesis in plant
cells.

Cellular respiration releases the chemical energy stored in glucose. Mitochondria
are the organelles where most cellular respiration happens. Ribosomes build
proteins by joining amino acids in the order given by messenger RNA.

The nucleus stores the genetic information of the cell as DNA. The cell membrane
controls which substances enter and leave the cell. Osmosis is the movement of
water across a membrane from a dilute solution to a concentrated one. Diffusion
moves particles from an area of high concentration to an area of low
concentration.
"""

MESSY = """Week 3 - Sorting
- quicksort
- merge sort
* heap
1. intro

See https://example.com/sorting for the slides.

    def quicksort(items):
        return sorted(items)

```python
x = [3, 1, 2]
print(sorted(x))
```

Merge sort splits a list into halves, sorts each half and merges the results.
Quicksort picks a pivot and partitions the list around that pivot element.
Heap sort builds a binary heap from the list and removes the largest item.
Insertion sort inserts each element into its place in a sorted prefix.
TODO
"""

#: Words the generator itself adds to a stem (everything else must come from
#: the material, which is how a word cut in half is caught).
TEMPLATE_WORDS = {
    "explain", "in", "your", "own", "words", "what", "is", "the", "role", "of",
    "according", "to", "material", "which", "these", "describes", "statement",
}


def context(text: str, title: str = "notes.pdf", page: int = 1) -> dict:
    return {"text": text, "document_title": title, "page_label": "Page", "page_number": page}


def sample_contexts() -> list[dict]:
    """The onboarding sample document, chunked exactly like an upload."""
    from apps.ai_engine.chunking import chunk_document
    from apps.ai_engine.extractors import extract_txt

    chunks = chunk_document(extract_txt(str(SAMPLE_FILE)))
    return [context(chunk.text, "how-to-study-with-studymate.txt", chunk.page_number) for chunk in chunks]


def flat(text: str) -> str:
    return " ".join((text or "").split())


def words_of(text: str) -> list[str]:
    return re.findall(r"[^\W_]+", text.lower())


def occurs_whole(fragment: str, material: str) -> bool:
    """True when ``fragment`` is in ``material`` and starts/ends on word boundaries."""
    fragment = flat(fragment)
    start = material.find(fragment)
    while start != -1:
        end = start + len(fragment)
        before = material[start - 1] if start else " "
        after = material[end] if end < len(material) else " "
        if not before.isalnum() and not after.isalnum():
            return True
        start = material.find(fragment, start + 1)
    return False


def quoted(explanation: str) -> str:
    """The source sentence an explanation quotes (between curly quotes)."""
    found = re.findall(r"“([^”]+)”", explanation)
    return found[-1] if found else ""


def unshorten(stem: str) -> str:
    return stem.strip().strip(ELLIPSIS).strip()


class FallbackQuizTestCase(SimpleTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.sample = sample_contexts()
        cls.sample_text = flat(" ".join(item["text"] for item in cls.sample))
        cls.biology = [context(BIOLOGY, "biology.pdf", 3)]
        cls.biology_text = flat(BIOLOGY)

    def quiz(self, contexts, count=10, mix=None) -> list[dict]:
        data = dev_provider.extractive_quiz(contexts, count=count, mix=mix)
        QuizOutput.model_validate(data)
        return data["questions"]

    def all_quizzes(self):
        """(questions, material text) pairs covering every question type."""
        mix = {"mcq": 6, "true_false": 4, "short_answer": 2}
        return [
            (self.quiz(self.sample, 12, mix), self.sample_text),
            (self.quiz(self.biology, 8, {"mcq": 4, "true_false": 2, "short_answer": 2}), self.biology_text),
            (self.quiz(self.sample, 10), self.sample_text),
        ]


class StemTests(FallbackQuizTestCase):
    def test_count_and_mix_are_respected(self):
        questions = self.quiz(self.sample, 10, {"mcq": 6, "true_false": 2, "short_answer": 2})
        types = [q["question_type"] for q in questions]
        self.assertEqual(len(questions), 10)
        self.assertEqual((types.count("mcq"), types.count("true_false"), types.count("short_answer")), (6, 2, 2))
        self.assertEqual(len(self.quiz(self.sample, 3)), 3)

    def test_stems_are_whole_words_and_at_most_160_characters(self):
        for questions, material in self.all_quizzes():
            material_words = set(words_of(material))
            for question in questions:
                stem = question["question"]
                self.assertLessEqual(len(stem), 160, stem)
                self.assertNotIn("\n", stem)
                for word in words_of(stem.replace(BLANK, " ")):
                    self.assertIn(word, material_words | TEMPLATE_WORDS, f"cut or invented word {word!r} in {stem!r}")
                if stem.endswith(ELLIPSIS):
                    self.assertGreater(len(stem), 100, f"shortened without need: {stem!r}")
                else:
                    self.assertRegex(stem, r"[.!?।]$", stem)

    def test_stems_never_come_from_headings_lists_code_or_urls(self):
        questions = self.quiz([context(MESSY)], 10, {"mcq": 4, "true_false": 2, "short_answer": 1})
        self.assertTrue(questions)
        for question in questions:
            text = " ".join([question["question"], question.get("answer_text", ""), *question["options"]])
            for junk in ("http", "example.com", "def ", "return ", "print(", "```", "x =", "TODO", "Week 3", "intro"):
                self.assertNotIn(junk, text, question)

    def test_no_sentence_fragments_from_hard_wrapped_lines(self):
        """A stem never starts in the middle of a sentence that was wrapped over lines."""
        for questions, material in self.all_quizzes():
            for question in questions:
                stem = question["question"]
                if stem.startswith((BLANK, ELLIPSIS)):
                    continue
                self.assertFalse(stem[0].islower(), stem)

    def test_tiny_or_empty_material_degrades_gracefully(self):
        self.assertEqual(self.quiz([], 5), [])
        self.assertEqual(self.quiz([context("Overview\n========\n\n- one\n- two\n")], 5), [])
        one = self.quiz([context("Osmosis is the movement of water across a membrane.")], 5,
                        {"mcq": 3, "true_false": 1, "short_answer": 1})
        self.assertLessEqual(len(one), 1)
        for question in one:
            self.assertNotEqual(question["question_type"], "mcq")


class MultipleChoiceTests(FallbackQuizTestCase):
    def mcqs(self):
        for questions, material in self.all_quizzes():
            for question in questions:
                if question["question_type"] == "mcq":
                    yield question, material

    def test_four_distinct_options_with_a_valid_answer(self):
        seen = 0
        for question, material in self.mcqs():
            seen += 1
            options = question["options"]
            self.assertEqual(len(options), 4, question)
            self.assertEqual(len({flat(o).casefold() for o in options}), 4, options)
            self.assertIn(question["correct_index"], range(4))
            for option in options:
                self.assertTrue(option.strip())
                self.assertTrue(occurs_whole(unshorten(option).casefold(), material.casefold()), f"{option!r} is not from the material")
                for other in options:
                    if other is not option:
                        self.assertNotIn(f" {flat(option).casefold()} ", f" {flat(other).casefold()} ", options)
        self.assertGreaterEqual(seen, 10)

    def test_cloze_blanks_a_key_term_of_a_real_sentence(self):
        cloze = 0
        for question, material in self.mcqs():
            stem = question["question"]
            if BLANK not in stem:
                continue
            cloze += 1
            answer = question["options"][question["correct_index"]]
            filled = unshorten(stem.replace(BLANK, answer))
            self.assertTrue(occurs_whole(filled, material), f"{filled!r} is not a sentence of the material")
            for index, option in enumerate(question["options"]):
                if index != question["correct_index"]:
                    self.assertFalse(
                        re.search(rf"(?<!\w){re.escape(option.casefold())}(?!\w)", stem.casefold()),
                        f"distractor {option!r} already appears in {stem!r}",
                    )
        self.assertGreaterEqual(cloze, 8)

    def test_answer_positions_are_spread(self):
        questions = self.quiz(self.sample, 10)
        positions = [q["correct_index"] for q in questions]
        self.assertGreaterEqual(len(set(positions)), 3, positions)

    def test_too_few_terms_gives_a_definition_question_not_junk(self):
        # Only two key terms (osmosis, diffusion): a cloze would need junk
        # distractors, so the osmosis sentence becomes "which describes ...".
        material = [context(
            "Osmosis is the movement of water through a membrane. "
            "Diffusion spreads particles from crowded regions to empty ones. "
            "Diffusion happens faster when the temperature rises. "
            "Diffusion stops once the concentration is even everywhere."
        )]
        questions = self.quiz(material, 2)
        self.assertEqual(len(questions), 1, questions)
        question = questions[0]
        self.assertEqual(question["question"], "According to the material, which of these describes osmosis?")
        self.assertEqual(question["options"][question["correct_index"]], "is the movement of water through a membrane")
        material_text = flat(material[0]["text"])
        self.assertEqual(len({o.casefold() for o in question["options"]}), 4)
        for option in question["options"]:
            self.assertIn(unshorten(option), material_text)
            self.assertNotIn("osmosis", option.lower())


class TrueFalseTests(FallbackQuizTestCase):
    def test_true_false_is_balanced_and_false_means_a_swapped_term(self):
        for questions, material in self.all_quizzes()[:2]:
            statements = [q for q in questions if q["question_type"] == "true_false"]
            self.assertTrue(statements)
            truths = [q["correct_index"] for q in statements]
            self.assertEqual(truths.count(1), len(truths) // 2, truths)
            for question in statements:
                statement = unshorten(question["question"])
                source = quoted(question["explanation"])
                self.assertTrue(occurs_whole(source, material), source)
                if question["correct_index"] == 0:
                    self.assertTrue(source.startswith(statement), (statement, source))
                    continue
                # Made false by a swapped term, never by negating the sentence.
                negations = lambda text: len(re.findall(r"\bnot\b|n't\b|\bnever\b", text.lower()))
                self.assertEqual(negations(statement), negations(source), (statement, source))
                old, new = words_of(source), words_of(statement)
                head = 0
                while head < min(len(old), len(new)) and old[head] == new[head]:
                    head += 1
                tail = 0
                while tail < min(len(old), len(new)) - head and old[-1 - tail] == new[-1 - tail]:
                    tail += 1
                self.assertLessEqual(len(old) - head - tail, 4, (statement, source))
                self.assertGreaterEqual(len(old) - head - tail, 1, (statement, source))


class ShortAnswerTests(FallbackQuizTestCase):
    def test_short_answers_have_a_model_answer_and_rubric(self):
        found = 0
        for questions, material in self.all_quizzes()[:2]:
            for question in questions:
                if question["question_type"] != "short_answer":
                    continue
                found += 1
                self.assertRegex(question["question"], r"^(Explain .+ in your own words\.|What is the role of .+\?)$")
                answer = question["answer_text"]
                self.assertTrue(occurs_whole(answer, material), answer)
                self.assertRegex(answer, r"[.!?।]$")
                rubric = question["rubric"]
                self.assertTrue(2 <= len(rubric) <= 3, rubric)
                answer_words = set(words_of(answer))
                for point in rubric:
                    self.assertNotRegex(point, r"[;\n]")
                    self.assertTrue(set(words_of(point)) <= answer_words, (point, answer))
                self.assertEqual(question["options"], [])
        self.assertEqual(found, 4)


class ExplanationAndSchemaTests(FallbackQuizTestCase):
    def test_explanations_quote_and_cite_the_source_sentence(self):
        for questions, material in self.all_quizzes():
            for question in questions:
                explanation = question["explanation"]
                self.assertRegex(explanation, r"\(Page \d+\)")
                self.assertTrue(occurs_whole(quoted(explanation), material), explanation)
                self.assertIsInstance(question["source_page"], int)
                self.assertTrue(question["topic"])
                self.assertLessEqual(len(question["topic"]), 60)

    def test_source_page_follows_the_passage(self):
        questions = self.quiz(self.biology, 6)
        self.assertEqual({q["source_page"] for q in questions}, {3})

    def test_same_material_gives_the_same_quiz_in_any_process(self):
        mix = {"mcq": 4, "true_false": 2, "short_answer": 2}
        here = dev_provider.extractive_quiz(self.biology, count=8, mix=mix)
        script = (
            "import json, sys\n"
            "from apps.ai_engine import dev_provider\n"
            "contexts, mix = json.load(sys.stdin)\n"
            "print(json.dumps(dev_provider.extractive_quiz(contexts, count=8, mix=mix)))\n"
        )
        payload = json.dumps([self.biology, mix])
        for seed in ("1", "4242"):
            result = subprocess.run(
                [sys.executable, "-c", script],
                input=payload, capture_output=True, text=True, check=True,
                cwd=settings.BASE_DIR, env={**os.environ, "PYTHONHASHSEED": seed},
            )
            self.assertEqual(json.loads(result.stdout), here)
        self.assertEqual(dev_provider.extractive_quiz(self.biology, count=8, mix=mix), here)

    def test_prompt_round_trip_through_the_fallback_client(self):
        """The rendered quiz prompt (with its quoted, hard-wrapped passages) yields the mix."""
        prompt = QUIZ_PROMPT.format(
            material_open="<<<STUDYMATE_MATERIAL>>>",
            material_close="<<<END_STUDYMATE_MATERIAL>>>",
            context=build_context_block(self.sample),
            count=10,
        ) + "\n" + QUIZ_MIX_INSTRUCTIONS.format(mcq=6, true_false=2, short_answer=2)
        output = GeminiClient(api_key="")._fallback_generate_structured(prompt, QuizOutput)
        types = [q.question_type for q in output.questions]
        self.assertEqual((types.count("mcq"), types.count("true_false"), types.count("short_answer")), (6, 2, 2))
        for question in output.questions:
            self.assertFalse(question.question[0].islower(), question.question)
