"""The landing page's live example: a configured demo account's real forecast, public, minimal."""

from __future__ import annotations

from django.core.cache import cache
from django.core.files.base import ContentFile
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from apps.learner import forecast, papers
from apps.learner.extraction import build_concept_map
from apps.learner.models import PastPaper
from apps.learner.tests.factories import make_course, make_document, make_user
from apps.learner.tests.test_forecast import PAPER_2021, PAPER_2023

URL = "/api/public/landing-example/"


class LandingExampleTests(TestCase):
    def setUp(self):
        cache.clear()
        self.user = make_user("demoexample")
        self.course = make_course(self.user, code="BIO 101", title="Photosynthesis")
        make_document(self.course)
        build_concept_map(self.course)
        self.client = APIClient()  # signed out

    def add_paper(self, year, text):
        paper = PastPaper(owner=self.user, course=self.course, year=year, term="Final", original_filename="p.txt",
                          file_type="txt", file_size=len(text))
        paper.file.save("p.txt", ContentFile(text.encode()), save=True)
        return papers.process_paper(paper)

    def test_not_configured_says_so(self):
        self.add_paper(2023, PAPER_2023)
        with override_settings(LANDING_EXAMPLE_USER=""):
            self.assertEqual(self.client.get(URL).status_code, 404)

    def test_an_account_without_past_papers_or_a_staff_account_is_not_shown(self):
        with override_settings(LANDING_EXAMPLE_USER="demoexample"):
            self.assertEqual(self.client.get(URL).status_code, 404)
        self.add_paper(2023, PAPER_2023)
        self.user.is_staff = True
        self.user.save(update_fields=["is_staff"])
        cache.clear()
        with override_settings(LANDING_EXAMPLE_USER="demoexample"):
            self.assertEqual(self.client.get(URL).status_code, 404)

    def test_the_real_forecast_signed_out_without_anything_personal(self):
        self.add_paper(2021, PAPER_2021)
        self.add_paper(2023, PAPER_2023)
        expected = forecast.build_forecast(self.user, self.course)
        with override_settings(LANDING_EXAMPLE_USER="demoexample"):
            response = self.client.get(URL)
        self.assertEqual(response.status_code, 200, response.content)
        data = response.json()
        self.assertEqual(data["course"], {"code": "BIO 101"})
        self.assertEqual(data["papers"], 2)
        self.assertEqual(data["years"], [2021, 2023])
        self.assertEqual(data["typical_total"], expected["typical_total"])
        self.assertEqual(data["at_risk_marks"], expected["at_risk_marks"])
        self.assertEqual([c["name"] for c in data["concepts"]], [c["name"] for c in expected["concepts"][:3]])
        top = data["concepts"][0]
        self.assertEqual(set(top), {"name", "band", "risk_marks", "share", "mastery"})
        self.assertEqual(top["share"], 1.0)  # relative to the largest share
        body = response.content.decode()
        for private in (self.user.username, self.user.email, self.user.full_name or "\u0000", str(self.course.pk)):
            self.assertNotIn(private, body)

    def test_it_is_cached(self):
        self.add_paper(2023, PAPER_2023)
        with override_settings(LANDING_EXAMPLE_USER="demoexample"):
            first = self.client.get(URL).json()
            PastPaper.objects.all().delete()
            self.assertEqual(self.client.get(URL).json(), first)
