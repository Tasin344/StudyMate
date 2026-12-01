"""The past-paper forecast API: uploads, papers, forecast and practice sets."""

from __future__ import annotations

import os
from unittest import mock

from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from apps.learner.extraction import build_concept_map
from apps.learner.models import PastPaper, PastQuestion
from apps.learner.throttles import PastPaperUploadThrottle

from .factories import make_course, make_document, make_user
from .test_forecast import PAPER_2021, PAPER_2023

PAPERS = "/api/learner/papers/"
FORECAST = "/api/learner/forecast/"
PRACTICE = "/api/learner/forecast/practice/"


@override_settings(LEARNER_BUILD_IN_THREAD=False, FORECAST_LLM_SEGMENTATION=False, FORECAST_LLM_PRACTICE=False)
class ForecastApiTests(TestCase):
    def setUp(self):
        cache.clear()
        self.user = make_user()
        self.course = make_course(self.user)
        make_document(self.course)
        build_concept_map(self.course)
        self.client = APIClient()
        self.client.force_authenticate(self.user)
        self.other = make_user("other")
        self.other_course = make_course(self.other, code="CHEM 101")

    def upload(self, text=PAPER_2023, year=2023, term="Final", name="final-2023.txt", course=None):
        file = SimpleUploadedFile(name, text.encode("utf-8"), content_type="text/plain")
        return self.client.post(PAPERS, {"course": str((course or self.course).pk), "year": year, "term": term,
                                         "file": file}, format="multipart")

    def test_upload_processes_the_paper(self):
        response = self.upload()
        self.assertEqual(response.status_code, 201, response.content)
        data = response.data
        self.assertEqual((data["year"], data["term"], data["label"]), (2023, "Final", "2023 Final"))
        self.assertEqual(data["status"], "ready")
        self.assertEqual(data["question_count"], 4)
        self.assertEqual(data["total_marks"], 30)
        detail = self.client.get(f"{PAPERS}{data['id']}/").data
        self.assertEqual([q["number"] for q in detail["questions"]], ["1(a)", "1(b)", "2", "3"])
        self.assertEqual(detail["questions"][0]["concepts"][0]["name"], "Light reactions")
        self.assertEqual(detail["questions"][3]["concepts"], [])

    def test_a_past_paper_is_not_study_material(self):
        self.upload()
        documents = self.client.get(f"/api/documents/?course={self.course.pk}").data
        titles = [d["title"] for d in documents.get("results", documents)]
        self.assertNotIn("final-2023.txt", titles)
        self.assertEqual(len(titles), 1)

    def test_list_is_own_and_per_course(self):
        self.upload()
        self.client.force_authenticate(self.other)
        self.assertEqual(self.client.get(PAPERS).data["results"], [])
        self.assertEqual(self.client.get(f"{PAPERS}?course={self.course.pk}").status_code, 404)
        self.client.force_authenticate(self.user)
        self.assertEqual(len(self.client.get(f"{PAPERS}?course={self.course.pk}").data["results"]), 1)
        self.assertEqual(self.client.get(f"{PAPERS}?course=not-a-uuid").status_code, 404)

    def test_upload_validation(self):
        self.assertEqual(self.upload(course=self.other_course).status_code, 404)
        self.assertEqual(self.upload(year=1900).status_code, 400)
        self.assertEqual(self.upload(year=2999).status_code, 400)
        image = self.upload(name="scan.png")
        self.assertEqual(image.status_code, 400)
        self.assertEqual(PastPaper.objects.count(), 0)

    @override_settings(FORECAST_MAX_PAPERS_PER_COURSE=1)
    def test_paper_limit_per_course(self):
        self.assertEqual(self.upload().status_code, 201)
        response = self.upload(year=2022)
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.data["error"]["code"], "paper_limit")

    def test_upload_is_rate_limited(self):
        with mock.patch.object(PastPaperUploadThrottle, "rate", "1/hour", create=True):
            self.assertEqual(self.upload().status_code, 201)
            self.assertEqual(self.upload(year=2022).status_code, 429)

    def test_delete_removes_the_paper_and_its_file(self):
        paper_id = self.upload().data["id"]
        path = PastPaper.objects.get(pk=paper_id).file.path
        self.assertTrue(os.path.exists(path))
        self.client.force_authenticate(self.other)
        self.assertEqual(self.client.delete(f"{PAPERS}{paper_id}/").status_code, 404)
        self.assertEqual(self.client.get(f"{PAPERS}{paper_id}/").status_code, 404)
        self.client.force_authenticate(self.user)
        with self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(self.client.delete(f"{PAPERS}{paper_id}/").status_code, 204)
        self.assertFalse(PastPaper.objects.filter(pk=paper_id).exists())
        self.assertFalse(PastQuestion.objects.exists())
        self.assertFalse(os.path.exists(path))

    def test_reprocess(self):
        paper_id = self.upload().data["id"]
        response = self.client.post(f"{PAPERS}{paper_id}/reprocess/")
        self.assertEqual(response.status_code, 202)
        self.assertEqual(response.data["status"], "ready")
        self.assertEqual(PastQuestion.objects.filter(paper_id=paper_id).count(), 4)

    def test_forecast(self):
        self.upload(PAPER_2021, year=2021, name="final-2021.txt")
        self.upload()
        response = self.client.get(f"{FORECAST}?course={self.course.pk}")
        self.assertEqual(response.status_code, 200)
        data = response.data
        self.assertEqual(data["papers"], 2)
        self.assertEqual(data["concepts"][0]["name"], "Calvin cycle")
        self.assertIn(data["concepts"][0]["band"], ("high", "medium", "low"))
        self.assertGreater(data["at_risk_marks"], 0)
        self.assertEqual(self.client.get(f"{FORECAST}?course={self.other_course.pk}").status_code, 404)
        # No course chosen: "Choose a course." (400), like the concept map and the diagnosis.
        self.assertEqual(self.client.get(FORECAST).status_code, 400)

    def test_practice(self):
        self.upload()
        response = self.client.post(PRACTICE, {"course": str(self.course.pk)}, format="json")
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(response.data["method"], "past_questions")
        self.assertGreaterEqual(response.data["quiz"]["question_count"], 1)
        quiz = self.client.get(f"/api/quizzes/{response.data['quiz']['id']}/")
        self.assertEqual(quiz.status_code, 200)
        empty = self.client.post(PRACTICE, {"course": str(self.course.pk), "concepts": [999999]}, format="json")
        self.assertEqual(empty.status_code, 409)
        self.assertEqual(self.client.post(PRACTICE, {"course": str(self.other_course.pk)}, format="json").status_code,
                         404)

    def test_signed_out(self):
        anonymous = APIClient()
        self.assertIn(anonymous.get(PAPERS).status_code, (401, 403))
        self.assertIn(anonymous.get(f"{FORECAST}?course={self.course.pk}").status_code, (401, 403))
