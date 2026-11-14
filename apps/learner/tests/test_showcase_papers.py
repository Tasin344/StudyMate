"""The showcase course's past papers: realistic layouts read by the real extractors, and the seeded forecast."""

from __future__ import annotations

import os
import tempfile

from django.test import SimpleTestCase, TestCase, override_settings

from apps.ai_engine.extractors import extract_text
from apps.documents.models import Chunk, Document, DocumentPage
from apps.documents.services import chunk_document
from apps.learner.extraction import build_concept_map
from apps.learner.forecast import build_forecast
from apps.learner.models import PastPaper
from apps.learner.papers import parse_full_marks, segment_text, total_marks
from apps.learner.showcase import MATERIALS, extracted_pages
from apps.learner.showcase.past_papers import PAST_PAPERS, ensure_past_papers, paper_bytes

from .factories import make_course, make_user


def paper_text(source) -> str:
    fd, path = tempfile.mkstemp(suffix=f".{source.file_type}")
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(paper_bytes(source))
        return "\n".join(text for _n, text in extract_text(path, source.file_type))
    finally:
        os.unlink(path)


class ShowcasePaperLayoutTests(SimpleTestCase):
    def test_every_paper_splits_into_its_questions(self):
        expected = {2021: (17, 90), 2022: (15, 84), 2023: (14, 84), 2024: (16, 90)}
        for source in PAST_PAPERS:
            with self.subTest(year=source.year, file_type=source.file_type):
                text = paper_text(source)
                segments = segment_text(text)
                self.assertEqual((len(segments), total_marks(segments)), expected[source.year])
                self.assertEqual(parse_full_marks(text), 60)
                self.assertTrue(all(s.text and "Answer any" not in s.text for s in segments))

    def test_the_pdf_paper_keeps_right_margin_marks(self):
        source = next(s for s in PAST_PAPERS if s.file_type == "pdf")
        segments = segment_text(paper_text(source))
        self.assertEqual(segments[0].number, "1(a)")
        self.assertEqual(segments[0].marks, 8)
        self.assertEqual([s.marks for s in segments if s.number.startswith("7")], [6, 6, 6])


@override_settings(LEARNER_BUILD_IN_THREAD=False, LEARNER_LLM_EXTRACTION=False, FORECAST_LLM_SEGMENTATION=False,
                   AI_PROVIDER="local")
class ShowcaseForecastTests(TestCase):
    def setUp(self):
        self.user = make_user("showcase-papers")
        self.course = make_course(self.user, code="BIO 101", title="Photosynthesis")
        for material in MATERIALS:
            pages = extracted_pages(material)
            document = Document.objects.create(
                owner=self.user, course=self.course, title=material.title, original_filename=material.filename,
                file_type=material.file_type, status=Document.Status.READY, page_count=len(pages))
            DocumentPage.objects.bulk_create([DocumentPage(document=document, page_number=n, text=t, char_count=len(t))
                                              for n, t in pages])
            Chunk.objects.bulk_create([
                Chunk(document=document, owner=self.user, course=self.course, index=c.index, text=c.text,
                      page_number=c.page_number, char_start=c.char_start, char_end=c.char_end)
                for c in chunk_document(pages)])
        build_concept_map(self.course)

    def test_seeded_papers_forecast_the_light_dependent_reactions(self):
        self.assertEqual(ensure_past_papers(self.user, self.course, log=lambda _m: None), 4)
        self.assertEqual(ensure_past_papers(self.user, self.course, log=lambda _m: None), 4)
        self.assertEqual(PastPaper.objects.filter(course=self.course).count(), 4)
        data = build_forecast(self.user, self.course)
        self.assertEqual(data["typical_total"], 60)
        self.assertEqual(data["years"], [2021, 2022, 2023, 2024])
        top = [row["name"] for row in data["concepts"][:4]]
        self.assertIn("Light-dependent reactions", top)
        # The recent papers moved towards the light reactions and the limiting factors.
        names = [row["name"] for row in data["concepts"]]
        self.assertLess(names.index("Electron transport chain"), names.index("Chloroplast"))
        self.assertLess(names.index("Limiting factor"), names.index("Pigment"))
