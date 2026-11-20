"""Scanned past papers: the pages are read by the model, like scanned lecture notes."""

from __future__ import annotations

import json
from unittest import mock

from django.core.files.base import ContentFile
from django.test import TestCase, override_settings

from apps.ai_engine import ocr
from apps.ai_engine.tests_ocr import OCR_ON, FakeModelMixin, scanned_pdf
from apps.core.models import UsageEvent
from apps.learner import papers
from apps.learner.models import PastPaper

from .factories import make_course, make_user

SCANNED_PAPER = """BIO 101 Final Examination 2023
Time: 3 hours Full marks: 30
Answer all questions.
1. (a) Explain the light reactions and how they split water. [6]
(b) What is ATP? [4]
2. Describe the Calvin cycle and carbon fixation. [10]
3. Discuss photorespiration in C3 plants. [10]"""


def paper_reply(numbers, call_number):
    return json.dumps({"pages": [{"page": 1, "text": SCANNED_PAPER}]})


@override_settings(
    **OCR_ON, GEMINI_TEXT_MODEL="gemini-flash-lite-latest", LEARNER_BUILD_IN_THREAD=False,
    FORECAST_LLM_SEGMENTATION=False, FORECAST_MAX_PAPER_PAGES=30,
)
class ScannedPaperTests(FakeModelMixin, TestCase):
    def setUp(self):
        self.user = make_user()
        self.course = make_course(self.user)

    def add_paper(self, data: bytes, name: str = "final-2023.pdf", file_type: str = "pdf") -> PastPaper:
        paper = PastPaper(owner=self.user, course=self.course, year=2023, term="Final", original_filename=name,
                          file_type=file_type, file_size=len(data))
        paper.file.save(name, ContentFile(data), save=True)
        return papers.process_paper(paper)

    def test_a_scanned_paper_is_read_and_split_into_questions(self):
        models = self.fake_model(paper_reply)
        paper = self.add_paper(scanned_pdf(1))
        self.assertEqual(paper.status, PastPaper.Status.READY, paper.status_message)
        self.assertEqual(paper.question_count, 4)
        self.assertEqual(paper.total_marks, 30)
        self.assertEqual(len(models.calls), 1)
        event = UsageEvent.objects.get(user=self.user, event_type=UsageEvent.EventType.AI_CALL)
        self.assertGreaterEqual(event.tokens_in, 1200)  # the page reading is billed

    @override_settings(GEMINI_API_KEY="")
    def test_without_a_model_the_paper_fails_with_the_plain_message(self):
        paper = self.add_paper(scanned_pdf(1))
        self.assertEqual(paper.status, PastPaper.Status.FAILED)
        self.assertEqual(paper.status_message, ocr.UNAVAILABLE_MESSAGE)

    def test_a_failing_model_gives_the_same_message(self):
        self.fake_model(lambda numbers, n: Exception("403 Forbidden <!DOCTYPE html>"))
        paper = self.add_paper(scanned_pdf(1))
        self.assertEqual(paper.status, PastPaper.Status.FAILED)
        self.assertEqual(paper.status_message, ocr.UNAVAILABLE_MESSAGE)

    @override_settings(FORECAST_MAX_PAPER_PAGES=2)
    def test_a_scan_longer_than_a_paper_may_be_is_not_read(self):
        models = self.fake_model(paper_reply)
        paper = self.add_paper(scanned_pdf(3))
        self.assertEqual(paper.status, PastPaper.Status.FAILED)
        self.assertIn("2 pages", paper.status_message)
        self.assertEqual(models.calls, [])

    def test_a_paper_without_text_no_longer_mentions_scanned_images(self):
        with mock.patch("apps.ai_engine.extractors.extract_text", return_value=[(1, "  ")]):
            paper = self.add_paper(b"%PDF-1.4 stand-in")
        self.assertEqual(paper.status, PastPaper.Status.FAILED)
        self.assertEqual(paper.status_message, "No readable text was found in this paper.")
