"""The research API: student flow, permissions, staff console endpoints, anonymised export."""

from __future__ import annotations

import csv
import io

from django.core.cache import cache
from django.test import TestCase
from rest_framework.test import APIClient

from apps.research.models import Assessment, Enrollment, Study
from apps.support.models import StaffAuditLog

from .factories import answer_all, enrolled, make_course, make_staff, make_study, make_user


class StudentApiTests(TestCase):
    def setUp(self):
        cache.clear()
        self.study = make_study(consent_text_en="You may stop at any time.", consent_text_bn="যেকোনো সময় থামতে পারেন।")
        self.user = make_user()
        self.course = make_course(self.user)
        self.client = APIClient()
        self.client.force_authenticate(self.user)

    def test_requires_sign_in(self):
        anonymous = APIClient()
        for url in ("/api/research/me/", "/api/research/studies/active/"):
            self.assertIn(anonymous.get(url).status_code, (401, 403))
        self.assertIn(anonymous.post("/api/research/enroll/", {"study": self.study.pk, "consent": True},
                                     format="json").status_code, (401, 403))

    def test_me_says_whether_the_studies_page_is_worth_showing(self):
        # Recruiting study: the menu shows "Studies".
        self.assertTrue(self.client.get("/api/research/me/").json()["open"])
        # Nothing recruiting and never enrolled: hidden (students without a study never see it).
        Study.objects.filter(pk=self.study.pk).update(status=Study.Status.CLOSED)
        self.assertFalse(self.client.get("/api/research/me/").json()["open"])
        # Enrolled in a study that has since closed: still shown (the student can read their part in it).
        Study.objects.filter(pk=self.study.pk).update(status=Study.Status.RECRUITING)
        classmate = enrolled(self.study, "classmate")
        Study.objects.filter(pk=self.study.pk).update(status=Study.Status.CLOSED)
        client = APIClient()
        client.force_authenticate(classmate.user)
        self.assertTrue(client.get("/api/research/me/").json()["open"])

    def test_active_studies_and_detail(self):
        make_study(title="Draft one", status=Study.Status.DRAFT)
        rows = self.client.get("/api/research/studies/active/").json()["results"]
        self.assertEqual([r["title"] for r in rows], ["Repair pilot"])
        row = rows[0]
        self.assertTrue(row["eligible"])
        self.assertEqual(row["consent_text"]["bn"], "যেকোনো সময় থামতে পারেন।")
        self.assertIsNone(row["enrollment"])
        self.assertEqual(row["test_size"], 10)
        stranger = APIClient()
        stranger.force_authenticate(make_user("nocourse"))
        detail = stranger.get(f"/api/research/studies/{self.study.pk}/").json()
        self.assertEqual((detail["eligible"], detail["ineligible_reason"]), (False, "no_course"))
        draft = Study.objects.get(title="Draft one")
        self.assertEqual(self.client.get(f"/api/research/studies/{draft.pk}/").status_code, 404)

    def test_join_take_tests_and_withdraw(self):
        res = self.client.post("/api/research/enroll/", {"study": self.study.pk, "consent": False}, format="json")
        self.assertEqual(res.status_code, 400)
        self.assertEqual(res.json()["error"]["code"], "consent_required")
        res = self.client.post("/api/research/enroll/", {"study": self.study.pk, "consent": True}, format="json")
        self.assertEqual(res.status_code, 201)
        body = res.json()
        self.assertEqual(body["study"]["enrollment"]["state"], "pretest")
        test = body["assessment"]
        self.assertEqual(len(test["items"]), 10)
        self.assertNotIn("correct_index", test["items"][0])
        self.assertEqual(self.client.get(f"/api/research/assessments/{test['id']}/").json()["id"], test["id"])
        self.assertEqual(self.client.get("/api/research/me/").json()["arm"], None)

        incomplete = {str(test["items"][0]["id"]): 0}
        res = self.client.post(f"/api/research/assessments/{test['id']}/submit/", {"answers": incomplete}, format="json")
        self.assertEqual(res.json()["error"]["code"], "incomplete")
        pre = Assessment.objects.get(pk=test["id"])
        res = self.client.post(f"/api/research/assessments/{test['id']}/submit/", {"answers": answer_all(pre)},
                               format="json")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()["score"], 100.0)
        self.assertEqual(res.json()["study"]["enrollment"]["state"], "active")
        self.assertEqual(res.json()["study"]["enrollment"]["days_left"], 7)
        me = self.client.get("/api/research/me/").json()
        self.assertIn(me["arm"], ("repair", "control"))
        self.assertEqual((me["study"], me["state"]), (self.study.pk, "active"))

        self.assertEqual(self.client.post(f"/api/research/studies/{self.study.pk}/post-test/").status_code, 409)
        Study.objects.filter(pk=self.study.pk).update(post_test_open=True)
        res = self.client.post(f"/api/research/studies/{self.study.pk}/post-test/")
        self.assertEqual(res.status_code, 201)
        post_id = res.json()["id"]
        detail = self.client.get(f"/api/research/studies/{self.study.pk}/").json()
        self.assertEqual(detail["enrollment"]["state"], "posttest")
        self.assertEqual(detail["enrollment"]["post_assessment"], post_id)

        res = self.client.post("/api/research/withdraw/", {"study": self.study.pk}, format="json")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()["enrollment"]["state"], "withdrawn")
        self.assertEqual(Assessment.objects.filter(enrollment__user=self.user).count(), 0)
        self.assertIsNone(self.client.get("/api/research/me/").json()["arm"])
        self.assertEqual(self.client.get(f"/api/research/assessments/{post_id}/").status_code, 404)

    def test_cannot_touch_someone_elses_test(self):
        other = enrolled(self.study, "other")
        Study.objects.filter(pk=self.study.pk).update(post_test_open=True)
        pre = other.assessments.get(kind="pre")
        self.assertEqual(self.client.get(f"/api/research/assessments/{pre.pk}/").status_code, 404)
        res = self.client.post(f"/api/research/assessments/{pre.pk}/submit/", {"answers": answer_all(pre)},
                               format="json")
        self.assertEqual(res.status_code, 404)
        self.assertEqual(self.client.post("/api/research/withdraw/", {"study": self.study.pk},
                                          format="json").status_code, 404)

    def test_students_cannot_use_staff_endpoints(self):
        for url in ("/api/research/staff/studies/", f"/api/research/staff/studies/{self.study.pk}/results/",
                    f"/api/research/staff/studies/{self.study.pk}/export.csv"):
            self.assertEqual(self.client.get(url).status_code, 403)


class StaffApiTests(TestCase):
    def setUp(self):
        cache.clear()
        self.staff = make_staff()
        self.client = APIClient()
        self.client.force_authenticate(self.staff)

    def create(self, **extra):
        payload = {"title": "Pilot", "scope": "codes", "course_codes": ["bio  101", "BIO 101"], "duration_days": 7}
        payload.update(extra)
        return self.client.post("/api/research/staff/studies/", payload, format="json")

    def test_create_prefills_consent_and_arms(self):
        res = self.create()
        self.assertEqual(res.status_code, 201, res.content)
        body = res.json()
        self.assertEqual(body["course_codes"], ["BIO 101"])
        self.assertEqual(body["status"], "draft")
        self.assertEqual(sorted(a["key"] for a in body["arms"]), ["control", "repair"])
        self.assertIn("leave the study", body["consent_text_en"].lower())
        self.assertTrue(body["consent_text_bn"])
        self.assertTrue(StaffAuditLog.objects.filter(action="research.study_create").exists())
        listing = self.client.get("/api/research/staff/studies/").json()
        self.assertEqual(len(listing["results"]), 1)
        self.assertIn("en", listing["consent_defaults"])

    def test_validation(self):
        self.assertEqual(self.create(course_codes=[]).status_code, 400)
        self.assertEqual(self.create(scope="any", course_codes=[]).status_code, 201)
        self.assertEqual(self.create(items_per_concept=3).status_code, 400)
        self.assertEqual(self.create(starts_on="2026-12-10", ends_on="2026-12-01").status_code, 400)

    def test_status_transitions_lock_the_design(self):
        study_id = self.create().json()["id"]
        url = f"/api/research/staff/studies/{study_id}/"
        self.assertEqual(self.client.patch(url, {"concepts_per_test": 6}, format="json").status_code, 200)
        self.assertEqual(self.client.post(url + "status/", {"status": "closed"}, format="json").status_code, 409)
        res = self.client.post(url + "status/", {"status": "recruiting"}, format="json")
        self.assertEqual(res.json()["status"], "recruiting")
        self.assertIsNotNone(res.json()["opened_at"])
        res = self.client.patch(url, {"concepts_per_test": 4}, format="json")
        self.assertEqual(res.status_code, 400)
        self.assertIn("concepts_per_test", res.content.decode())
        self.assertEqual(self.client.patch(url, {"title": "Renamed"}, format="json").status_code, 200)
        self.assertEqual(self.client.post(url + "open-post-test/").json()["post_test_open"], True)
        self.assertEqual(self.client.post(url + "status/", {"status": "closed"}, format="json").status_code, 200)
        self.assertEqual(self.client.patch(url, {"title": "Again"}, format="json").status_code, 400)
        self.assertEqual(self.client.post(url + "open-post-test/").status_code, 409)

    def test_delete_only_without_participants(self):
        study = make_study(created_by=self.staff)
        enrolled(study)
        self.assertEqual(self.client.delete(f"/api/research/staff/studies/{study.pk}/").status_code, 409)
        empty = make_study(title="Empty", status=Study.Status.DRAFT)
        self.assertEqual(self.client.delete(f"/api/research/staff/studies/{empty.pk}/").status_code, 204)

    def test_enrollments_results_and_anonymised_export(self):
        study = make_study(created_by=self.staff)
        people = [enrolled(study, f"student{i}", pre_correct=i % 2 == 0) for i in range(6)]
        make_user("waiting")
        Study.objects.filter(pk=study.pk).update(post_test_open=True)
        from apps.research import services
        for e in people[:4]:
            e.refresh_from_db()
            post = services.post_test(e)
            services.submit(post, answer_all(post))
        services.withdraw(Enrollment.objects.get(pk=people[5].pk))

        rows = self.client.get(f"/api/research/staff/studies/{study.pk}/enrollments/").json()["results"]
        self.assertEqual(len(rows), 6)
        self.assertTrue(all(r["participant"].startswith("P-") for r in rows))
        self.assertNotIn("pre_score", rows[0])

        summary = self.client.get(f"/api/research/staff/studies/{study.pk}/results/").json()
        self.assertEqual(summary["consented"], 6)
        arms = summary["arms"]
        self.assertEqual(arms["repair"]["randomised"] + arms["control"]["randomised"], 6)
        self.assertEqual(arms["repair"]["completed"] + arms["control"]["completed"], 4)
        self.assertEqual(arms["repair"]["withdrawn"] + arms["control"]["withdrawn"], 1)
        self.assertEqual(summary["status_counts"]["withdrawn"], 1)

        res = self.client.get(f"/api/research/staff/studies/{study.pk}/export.csv")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res["Content-Type"], "text/csv; charset=utf-8")
        text = res.content.decode()
        for e in people:
            self.assertNotIn(e.user.username, text)
            self.assertNotIn(e.user.email, text)
        data = list(csv.DictReader(io.StringIO(text)))
        self.assertEqual(len(data), 6)
        self.assertNotIn("user", data[0])
        complete = [r for r in data if r["post_score"]]
        self.assertEqual(len(complete), 4)
        self.assertTrue(all(r["gain"] != "" for r in complete))
        self.assertTrue(StaffAuditLog.objects.filter(action="research.export").exists())
