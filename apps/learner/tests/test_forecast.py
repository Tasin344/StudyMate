"""The exam forecast: marks shares with recency weighting, risk, practice sets and the exam-prep weighting."""

from __future__ import annotations

from types import SimpleNamespace
from unittest import mock

from django.core.files.base import ContentFile
from django.test import SimpleTestCase, TestCase, override_settings

from apps.ai_engine.schemas import GeneratedQuestion, QuizOutput
from apps.core.models import UsageEvent
from apps.learner import forecast, papers
from apps.learner.extraction import build_concept_map
from apps.learner.forecast import PaperData, QuestionData, concept_stats, rank_by_frequency, rank_by_weight
from apps.learner.models import Concept, ConceptMap, ConceptMastery, PastPaper, PastQuestionConcept
from apps.quizzes.models import Question

from .factories import make_course, make_document, make_user

PAPER_2023 = """BIO 101 Final Examination 2023
Time: 3 hours Full marks: 30
Answer all questions.
1. (a) Explain the light reactions and how they split water. [6]
(b) What is ATP? [4]
2. Describe the Calvin cycle and carbon fixation. [10]
3. Discuss the history of botany in Bengal. [10]
"""
PAPER_2021 = """BIO 101 Final 2021
1. Describe the Calvin cycle. [12]
2. What is the role of chlorophyll in the chloroplast? [8]
"""


def paper(pid, year, *questions):
    return PaperData(id=pid, year=year, order=pid, questions=[
        QuestionData(id=f"{pid}-{n}", number=str(n), text="q", marks=marks, links=list(links))
        for n, (marks, links) in enumerate(questions, 1)
    ])


class ForecastMathTests(SimpleTestCase):
    def test_recency_weighting_favours_the_newer_paper(self):
        papers_ = [paper(1, 2022, (8, [("A", 1.0)]), (2, [("B", 1.0)])),
                   paper(2, 2023, (2, [("A", 1.0)]), (8, [("B", 1.0)]))]
        stats, _ = concept_stats(papers_, decay=0.5)
        self.assertAlmostEqual(stats["A"].weight, 0.4)
        self.assertAlmostEqual(stats["B"].weight, 0.6)
        self.assertEqual(rank_by_weight(stats), ["B", "A"])
        flat, _ = concept_stats(papers_, decay=1.0)
        self.assertAlmostEqual(flat["A"].weight, 0.5)
        self.assertAlmostEqual(flat["A"].share, 0.5)
        self.assertEqual(stats["A"].papers, {1, 2})
        self.assertEqual(stats["A"].last_year, 2023)

    def test_marks_split_by_confidence_and_unlinked_share(self):
        stats, unlinked = concept_stats([paper(1, 2024, (10, [("A", 1.0), ("B", 0.5)]), (5, []), (5, [("B", 1.0)]))],
                                        decay=0.7)
        self.assertAlmostEqual(stats["A"].weight, 10 / 20 * 2 / 3)
        self.assertAlmostEqual(stats["B"].weight, 10 / 20 / 3 + 5 / 20)
        self.assertAlmostEqual(unlinked["weight"], 0.25)
        self.assertEqual(len(unlinked["questions"]), 1)

    def test_missing_marks_get_the_median_and_unmarked_papers_count_questions(self):
        stats, _ = concept_stats([paper(1, 2024, (4, [("A", 1)]), (None, [("B", 1)]), (6, [("C", 1)]))], decay=1)
        self.assertAlmostEqual(stats["B"].weight, 5 / 15)
        stats, _ = concept_stats([paper(1, 2024, (None, [("A", 1)]), (None, [("B", 1)]))], decay=1)
        self.assertAlmostEqual(stats["A"].weight, 0.5)

    def test_frequency_ranking_counts_papers(self):
        papers_ = [paper(1, 2021, (1, [("A", 1)]), (9, [("B", 1)])), paper(2, 2022, (1, [("A", 1)])),
                   paper(3, 2023, (1, [("A", 1)]), (9, [("C", 1)]))]
        stats, _ = concept_stats(papers_, decay=0.7)
        self.assertEqual(rank_by_frequency(stats)[0], "A")
        self.assertEqual(rank_by_weight(stats)[0], "C")


@override_settings(LEARNER_BUILD_IN_THREAD=False, FORECAST_LLM_SEGMENTATION=False, FORECAST_LLM_PRACTICE=False)
class ForecastServiceTests(TestCase):
    def setUp(self):
        self.user = make_user()
        self.course = make_course(self.user)
        make_document(self.course)
        build_concept_map(self.course)
        self.light = Concept.objects.get(course=self.course, key="light reaction")
        self.calvin = Concept.objects.get(course=self.course, key="calvin cycle")

    def add_paper(self, year, text, term="Final"):
        paper = PastPaper(owner=self.user, course=self.course, year=year, term=term, original_filename="p.txt",
                          file_type="txt", file_size=len(text))
        paper.file.save("p.txt", ContentFile(text.encode()), save=True)
        return papers.process_paper(paper)

    def test_processing_splits_links_and_keeps_unmatched_questions(self):
        paper = self.add_paper(2023, PAPER_2023)
        self.assertEqual(paper.status, PastPaper.Status.READY, paper.status_message)
        self.assertEqual(paper.segmenter, "heuristic")
        self.assertEqual(paper.question_count, 4)
        self.assertEqual(paper.total_marks, 30)
        links = {(link.question.number, link.concept.key) for link in
                 PastQuestionConcept.objects.filter(question__paper=paper).select_related("question", "concept")}
        self.assertIn(("1(a)", "light reaction"), links)
        self.assertIn(("2", "calvin cycle"), links)
        self.assertFalse(any(number == "3" for number, _ in links))
        self.assertIsNotNone(paper.linked_at)

    def test_unreadable_paper_fails_with_a_message(self):
        paper = self.add_paper(2023, "Lecture notes without any numbered question.")
        self.assertEqual(paper.status, PastPaper.Status.FAILED)
        self.assertIn("No numbered questions", paper.status_message)

    def test_forecast_ranks_by_marks_times_missing_mastery(self):
        self.add_paper(2021, PAPER_2021)
        self.add_paper(2023, PAPER_2023)
        data = forecast.build_forecast(self.user, self.course)
        self.assertEqual(data["papers"], 2)
        self.assertEqual(data["years"], [2021, 2023])
        self.assertEqual(data["typical_total"], 25.0)  # 2023: "Full marks: 30"; 2021: no header, 20 marks
        rows = {row["name"]: row for row in data["concepts"]}
        calvin = rows[self.calvin.name]
        self.assertEqual(calvin["frequency"], 2)
        self.assertEqual(calvin["last_seen"], {"year": 2023, "term": "Final"})
        self.assertEqual(calvin["questions"][0]["year"], 2023)
        self.assertAlmostEqual(calvin["risk"], calvin["weight"] * (1 - calvin["mastery"]), places=3)
        self.assertEqual(data["concepts"][0]["name"], self.calvin.name)
        self.assertEqual(data["unlinked"]["count"], 1)
        self.assertIn("botany", data["unlinked"]["questions"][0]["text"])
        # Mastering the Calvin cycle moves it below the light reactions.
        ConceptMastery.objects.create(user=self.user, concept=self.calvin, course=self.course, probability=0.98)
        ranked = [row["name"] for row in forecast.build_forecast(self.user, self.course)["concepts"]]
        self.assertLess(ranked.index(self.light.name), ranked.index(self.calvin.name))

    def test_forecast_without_papers_is_empty(self):
        data = forecast.build_forecast(self.user, self.course)
        self.assertEqual((data["papers"], data["concepts"], data["unlinked"]["count"]), (0, [], 0))

    def test_rebuilt_concept_map_relinks_the_papers(self):
        paper = self.add_paper(2023, PAPER_2023)
        PastQuestionConcept.objects.filter(question__paper=paper).delete()
        from django.utils import timezone

        ConceptMap.objects.filter(course=self.course).update(built_at=timezone.now())
        forecast.build_forecast(self.user, self.course)
        self.assertTrue(PastQuestionConcept.objects.filter(question__paper=paper).exists())

    def test_exam_prep_plan_weights_concepts_by_forecast_risk(self):
        from apps.planner.study_plan import collect_topics

        self.add_paper(2023, PAPER_2023)
        weights = dict(forecast.exam_weights(self.user, self.course))
        self.assertEqual(max(weights.values()), 1.0)
        topics = [name for name, _w in collect_topics(self.user, self.course)]
        top = max(weights, key=weights.get)
        self.assertEqual(topics[0], top)

    def test_exam_weights_without_a_forecast(self):
        self.assertEqual(forecast.exam_weights(self.user, self.course), [])
        self.assertEqual(forecast.exam_weights(self.user), [])

    def test_practice_set_from_past_questions(self):
        self.add_paper(2021, PAPER_2021)
        self.add_paper(2023, PAPER_2023)
        result = forecast.build_practice_set(self.user, self.course, concept_ids=[self.calvin.pk])
        self.assertEqual(result["method"], "past_questions")
        quiz = result["quiz"]
        questions = list(quiz.questions.order_by("order"))
        self.assertEqual([q.text for q in questions],
                         ["Describe the Calvin cycle and carbon fixation.", "Describe the Calvin cycle."])
        self.assertEqual(questions[0].question_type, "short_answer")
        self.assertEqual(questions[0].points, 10)
        self.assertIn("2023 Final", questions[0].explanation)
        self.assertIn("Calvin cycle", questions[0].rubric)
        self.assertTrue(questions[0].concept_links.filter(concept=self.calvin).exists())

    def test_practice_set_needs_past_questions(self):
        with self.assertRaises(forecast.NothingToPractise):
            forecast.build_practice_set(self.user, self.course)

    @override_settings(FORECAST_LLM_PRACTICE=True)
    def test_generated_practice_set_is_modelled_on_past_questions(self):
        self.add_paper(2023, PAPER_2023)
        prompts = []
        output = QuizOutput(questions=[GeneratedQuestion(
            question="Explain why the Calvin cycle stops in the dark.", question_type="short_answer",
            answer_text="It needs ATP and NADPH from the light reactions.", rubric=["needs ATP", "needs NADPH"],
            topic=self.calvin.name)])

        def generate(prompt, **kwargs):
            prompts.append(prompt)
            return output

        client = SimpleNamespace(generate_structured=generate, use_fallback=False)
        context = SimpleNamespace(contexts=[{"text": "The Calvin cycle uses ATP.", "document_title": "Slides",
                                             "page_number": 3}])
        with mock.patch("apps.ai_engine.generation.GenerationService.build_context", return_value=context):
            result = forecast.build_practice_set(self.user, self.course, concept_ids=[self.calvin.pk], client=client)
        self.assertEqual(result["method"], "generated")
        self.assertIn("Describe the Calvin cycle and carbon fixation.", prompts[0])
        question = Question.objects.get(quiz=result["quiz"])
        self.assertEqual(question.text, "Explain why the Calvin cycle stops in the dark.")
        self.assertEqual(question.points, 10)
        self.assertTrue(UsageEvent.objects.filter(user=self.user, event_type="quiz_generated").exists())
