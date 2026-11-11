"""Tests for the experimental evaluation harness.

The harness is what the proposal's objective (g) rests on, so the yardstick
it uses has to be tested as carefully as the pipeline it measures.  A rubric
that is too generous would report a broken pipeline as a working one, and a
rubric that is too strict would report a working one as broken.
"""

from __future__ import annotations

import json
from pathlib import Path

from django.conf import settings
from django.test import SimpleTestCase

from apps.ai_engine.evaluation import (
    CORRECT_COVERAGE,
    AnswerRecord,
    EvaluationQuestion,
    Material,
    MaterialDocument,
    Metrics,
    best_threshold,
    build_report,
    compute_metrics,
    grounded_ratio,
    key_point_coverage,
    load_questions,
    render_markdown,
    retrieval_hit,
    sweep_thresholds,
)


def question(
    identifier: str = "in-01",
    scope: str = "in",
    key_points: tuple[str, ...] = ("cosine similarity",),
) -> EvaluationQuestion:
    """A question of the evaluation set."""
    return EvaluationQuestion(
        id=identifier,
        question="How is the cosine similarity computed?",
        scope=scope,
        source="RAG Fundamentals",
        reference="The cosine similarity compares two vectors.",
        key_points=key_points,
    )


def record(
    identifier: str = "in-01",
    scope: str = "in",
    status: str = "grounded",
    similarity: float = 0.8,
    correct: bool = True,
    coverage: float = 1.0,
) -> AnswerRecord:
    """One answer of a run."""
    return AnswerRecord(
        question_id=identifier,
        scope=scope,
        status=status,
        question="How is the cosine similarity computed?",
        answer="The cosine similarity compares two vectors.",
        top_similarity=similarity,
        coverage=coverage,
        correct=correct,
    )


# --------------------------------------------------------------------------
# The rubric
# --------------------------------------------------------------------------
class KeyPointCoverageTests(SimpleTestCase):
    def test_an_answer_with_every_key_point_is_fully_covered(self):
        answer = "The cosine similarity compares the two vectors of the query and the passage."
        score = key_point_coverage(answer, ("cosine similarity", "two vectors"))

        self.assertEqual(score, 1.0)

    def test_an_answer_without_the_key_point_is_not_covered(self):
        answer = "The system reads the file and stores the pages in the database."
        score = key_point_coverage(answer, ("cosine similarity",))

        self.assertEqual(score, 0.0)

    def test_a_different_ending_of_the_word_still_counts(self):
        # "refuse" against "refused" - a rubric that demands the exact form
        # would fail every answer that is not a copy of the material.
        score = key_point_coverage("The system refused to answer.", ("refuse",))

        self.assertEqual(score, 1.0)

    def test_a_short_word_is_not_matched_by_a_longer_one(self):
        # "f1" and "f12" are different things, and a rubric that matched
        # them would score an answer with the wrong formula as correct.
        score = key_point_coverage("The measure is computed from f12.", ("f1",))

        self.assertEqual(score, 0.0)

    def test_a_long_key_point_may_miss_a_single_word(self):
        # "the", "of" and "a" are stop words and are dropped, so a key point
        # of three words is checked on the two that carry the meaning.
        score = key_point_coverage("The passage is ranked by cosine similarity.", ("ranked by cosine similarity",))

        self.assertEqual(score, 1.0)

    def test_a_two_word_key_point_has_to_be_complete(self):
        score = key_point_coverage("The cosine distance is used.", ("cosine similarity",))

        self.assertEqual(score, 0.0)

    def test_an_empty_answer_covers_nothing(self):
        self.assertEqual(key_point_coverage("", ("cosine similarity",)), 0.0)

    def test_a_question_without_key_points_covers_nothing(self):
        self.assertEqual(key_point_coverage("An answer.", ()), 0.0)


class GroundedRatioTests(SimpleTestCase):
    def test_a_quoted_answer_is_fully_grounded(self):
        material = set("the passage is ranked by cosine similarity".split())

        self.assertEqual(grounded_ratio("the passage is ranked by cosine similarity", material), 1.0)

    def test_an_answer_about_something_else_is_not_grounded(self):
        material = set("the passage is ranked by cosine similarity".split())

        score = grounded_ratio("cricket was played in Dhaka last Sunday", material)

        self.assertLess(score, 0.3)


# --------------------------------------------------------------------------
# The retrieval
# --------------------------------------------------------------------------
class RetrievalHitTests(SimpleTestCase):
    class Chunk:
        """The part of a retrieved chunk the hit test looks at."""

        def __init__(self, text: str):
            self.text = text

    def test_a_passage_with_the_key_points_is_a_hit(self):
        chunks = [self.Chunk("The cosine similarity compares two vectors.")]

        self.assertTrue(retrieval_hit(chunks, ("cosine similarity", "two vectors")))

    def test_a_passage_without_the_key_points_is_not_a_hit(self):
        chunks = [self.Chunk("The document is split into pages before it is indexed.")]

        self.assertFalse(retrieval_hit(chunks, ("cosine similarity",)))

    def test_a_question_without_key_points_has_no_verdict(self):
        self.assertIsNone(retrieval_hit([], ()))

    def test_the_best_of_the_passages_decides(self):
        chunks = [
            self.Chunk("Something else entirely."),
            self.Chunk("The cosine similarity compares two vectors."),
        ]

        self.assertTrue(retrieval_hit(chunks, ("cosine similarity",)))


# --------------------------------------------------------------------------
# The metrics
# --------------------------------------------------------------------------
class ComputeMetricsTests(SimpleTestCase):
    def test_the_numbers_of_a_run(self):
        records = [
            record("in-01", "in", correct=True),
            record("in-02", "in", correct=True),
            record("in-03", "in", status="grounded", correct=False, coverage=0.2),
            record("in-04", "in", status="not_found", correct=False),
            record("out-01", "out", status="not_found", correct=False),
            record("out-02", "out", status="grounded", correct=False),
        ]

        metrics = compute_metrics(records)

        self.assertEqual(metrics.total, 6)
        self.assertEqual(metrics.in_scope, 4)
        self.assertEqual(metrics.out_scope, 2)
        self.assertEqual(metrics.correct, 2)
        self.assertAlmostEqual(metrics.accuracy, 0.5)
        self.assertEqual(metrics.false_refusals, 1)
        self.assertAlmostEqual(metrics.false_refusal_rate, 0.25)
        self.assertEqual(metrics.refused_out_of_scope, 1)
        self.assertAlmostEqual(metrics.refusal_accuracy, 0.5)

    def test_an_answer_that_is_not_complete_is_counted_separately(self):
        records = [
            record("in-01", "in", correct=True),
            record("in-02", "in", status="grounded", correct=False, coverage=0.2),
        ]

        metrics = compute_metrics(records)

        self.assertEqual(metrics.correct, 1)
        self.assertEqual(metrics.incomplete, 1)
        self.assertAlmostEqual(metrics.incomplete_rate, 0.5)

    def test_a_refusal_is_not_an_incomplete_answer(self):
        records = [record("in-01", "in", status="not_found", correct=False)]

        metrics = compute_metrics(records)

        self.assertEqual(metrics.incomplete, 0)
        self.assertEqual(metrics.false_refusals, 1)

    def test_an_empty_run_does_not_divide_by_zero(self):
        metrics = compute_metrics([])

        self.assertEqual(metrics.total, 0)
        self.assertEqual(metrics.accuracy, 0.0)


# --------------------------------------------------------------------------
# The sweeps
# --------------------------------------------------------------------------
class ThresholdSweepTests(SimpleTestCase):
    def setUp(self):
        self.records = [
            record("in-01", "in", similarity=0.9, correct=True),
            record("in-02", "in", similarity=0.4, correct=True),
            record("in-03", "in", similarity=0.1, correct=False),
            record("out-01", "out", status="not_found", similarity=0.0),
            record("out-02", "out", status="grounded", similarity=0.2),
        ]

    def test_a_higher_threshold_refuses_more(self):
        rows = sweep_thresholds(self.records, [0.0, 0.5, 0.9])

        answered = [row["answered_in_scope"] for row in rows]
        self.assertEqual(answered, sorted(answered, reverse=True))
        self.assertEqual(answered[0], 3)

    def test_a_threshold_below_the_similarity_answers_the_question(self):
        rows = sweep_thresholds(self.records, [0.0])

        self.assertEqual(rows[0]["answered_in_scope"], 3)
        self.assertEqual(rows[0]["false_refusals"], 0)

    def test_a_threshold_above_the_similarity_refuses_the_question(self):
        rows = sweep_thresholds(self.records, [0.95])

        self.assertEqual(rows[0]["answered_in_scope"], 0)
        self.assertEqual(rows[0]["false_refusals"], 3)

    def test_the_sweep_counts_the_refusals_of_the_out_of_scope_questions(self):
        rows = sweep_thresholds(self.records, [0.0, 0.5])

        # At 0.0 the out-of-scope question with a similarity of 0.2 is
        # answered, at 0.5 it is refused.
        self.assertEqual(rows[0]["refused_out_of_scope"], 1)
        self.assertEqual(rows[1]["refused_out_of_scope"], 2)

    def test_a_question_the_model_refused_stays_refused(self):
        # The sweep replays the recorded answers, so it never claims that a
        # lower threshold would have produced an answer that was not given.
        records = [record("in-01", "in", status="not_found", similarity=0.9, correct=False)]

        rows = sweep_thresholds(records, [0.0])

        self.assertEqual(rows[0]["answered_in_scope"], 0)
        self.assertEqual(rows[0]["false_refusals"], 1)

    def test_the_best_threshold_is_the_one_with_the_best_balance(self):
        rows = sweep_thresholds(self.records, [0.0, 0.5, 0.9])

        best = best_threshold(rows)

        self.assertEqual(best["threshold"], 0.5)

    def test_an_empty_sweep_has_no_best_threshold(self):
        self.assertIsNone(best_threshold([]))


# --------------------------------------------------------------------------
# The question set
# --------------------------------------------------------------------------
class LoadQuestionsTests(SimpleTestCase):
    def test_the_question_set_of_the_project_is_read(self):
        path = Path(settings.BASE_DIR) / "evaluation" / "question_set.json"

        questions = load_questions(path)

        self.assertGreaterEqual(len(questions), 40)
        self.assertTrue(any(item.is_in_scope for item in questions))
        self.assertTrue(any(not item.is_in_scope for item in questions))

    def test_every_in_scope_question_of_the_project_has_key_points(self):
        path = Path(settings.BASE_DIR) / "evaluation" / "question_set.json"

        questions = load_questions(path)

        for item in questions:
            if item.is_in_scope:
                self.assertTrue(item.key_points, f"{item.id} has no key points")

    def test_the_identifiers_are_unique(self):
        path = Path(settings.BASE_DIR) / "evaluation" / "question_set.json"

        questions = load_questions(path)

        identifiers = [item.id for item in questions]
        self.assertEqual(len(identifiers), len(set(identifiers)))

    def test_an_unknown_scope_is_refused(self):
        # The scratch file is written inside the project, like every other
        # file this project produces.
        directory = Path(settings.BASE_DIR) / ".evaluation_test"
        directory.mkdir(parents=True, exist_ok=True)
        try:
            path = directory / "questions.json"
            path.write_text(
                json.dumps(
                    [{"id": "x-01", "question": "A question?", "scope": "sideways"}]
                ),
                encoding="utf-8",
            )

            with self.assertRaises(ValueError):
                load_questions(path)
        finally:
            path.unlink(missing_ok=True)
            directory.rmdir()


# --------------------------------------------------------------------------
# The report
# --------------------------------------------------------------------------
class ReportTests(SimpleTestCase):
    def setUp(self):
        self.material = Material(
            documents=[
                MaterialDocument(
                    title="RAG Fundamentals",
                    pages=[(1, "The cosine similarity compares two vectors.")],
                )
            ],
            source="corpus",
        )
        self.questions = [question()]

    def _report(self, **kwargs) -> dict:
        defaults = {
            "material": self.material,
            "questions": self.questions,
            "configuration": {"chunk_size": 900, "top_k": 6},
            "rag_metrics": compute_metrics([record()]),
            "rag_records": [record()],
            "baseline_metrics": None,
            "baseline_records": None,
            "baseline_note": "no key",
        }
        defaults.update(kwargs)
        return build_report(**defaults)

    def test_a_report_without_a_baseline_says_why(self):
        report = self._report()

        self.assertFalse(report["baseline"]["available"])
        self.assertEqual(report["baseline"]["reason"], "no key")

    def test_a_report_with_a_baseline_compares_the_two(self):
        report = self._report(
            baseline_metrics=compute_metrics([record(correct=False)]),
            baseline_records=[record(correct=False)],
        )

        self.assertIn("comparison", report)
        self.assertAlmostEqual(report["comparison"]["accuracy_gain"], 1.0)

    def test_the_markdown_of_a_report_without_a_baseline_has_one_column(self):
        report = self._report()

        text = render_markdown(report)

        self.assertIn("| Metric | RAG |", text)
        self.assertNotIn("| Metric | RAG | Plain LLM |", text)
        self.assertIn("The plain LLM baseline was not run", text)

    def test_the_markdown_of_a_report_with_a_baseline_has_two_columns(self):
        report = self._report(
            baseline_metrics=compute_metrics([record(correct=False)]),
            baseline_records=[record(correct=False)],
        )

        text = render_markdown(report)

        self.assertIn("| Metric | RAG | Plain LLM |", text)

    def test_the_sweep_table_does_not_repeat_its_own_key(self):
        report = self._report(
            sweep={
                "top_k": [
                    {
                        "questions": 50,
                        "in_scope": 40,
                        "retrieval_hits": 39,
                        "retrieval_hit_rate": 0.975,
                        "mean_top_similarity": 0.5733,
                        "mean_latency_ms": 1.1,
                        "top_k": 6,
                    }
                ]
            }
        )

        text = render_markdown(report)

        header = [line for line in text.splitlines() if line.startswith("| top k")][0]
        self.assertEqual(header.count("top k"), 1)

    def test_the_report_lists_the_questions_that_went_wrong(self):
        report = self._report(
            rag_records=[
                record("in-01", "in", correct=True),
                record("in-02", "in", status="not_found", correct=False),
            ]
        )

        text = render_markdown(report)

        self.assertIn("Where the pipeline fell short", text)
        self.assertIn("not_found", text)

    def test_the_report_names_the_limitations_of_the_fallback(self):
        report = self._report(provider={"mode": "local fallback"})

        text = render_markdown(report)

        self.assertIn("## Limitations", text)
        self.assertIn("local fallback provider", text)


# --------------------------------------------------------------------------
# The material
# --------------------------------------------------------------------------
class MaterialTests(SimpleTestCase):
    def test_the_pages_of_the_material_are_counted(self):
        material = Material(
            documents=[
                MaterialDocument(title="A", pages=[(1, "one"), (2, "two")]),
                MaterialDocument(title="B", pages=[(1, "three")]),
            ]
        )

        self.assertEqual(material.page_count, 3)
        self.assertEqual(material.titles, ["A", "B"])
        self.assertIn("three", material.text)


class RubricThresholdTests(SimpleTestCase):
    def test_the_correctness_threshold_is_stated_in_the_module(self):
        # The rubric is only meaningful next to the number it uses; a change
        # of the threshold has to be visible in the report.
        self.assertAlmostEqual(CORRECT_COVERAGE, 0.6)
        self.assertIsInstance(Metrics(), Metrics)
