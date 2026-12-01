"""The learner API: map, diagnosis, focus, concept detail, repair sessions and rebuilds."""

from __future__ import annotations

from unittest import mock

from django.core.cache import cache
from rest_framework.test import APIClient

from apps.learner.models import Concept, ConceptMap, ConceptMastery
from apps.learner.throttles import LearnerRebuildThrottle

from .factories import make_course, make_deck, make_document, make_user
from .test_services import WRONG, LearnerFixture


class MapApiTests(LearnerFixture):
    def test_map_has_nodes_with_mastery_edges_and_layout_hints(self):
        self.submit([WRONG, WRONG, WRONG, WRONG, 0])
        response = self.client.get("/api/learner/map/", {"course": str(self.course.pk)})
        self.assertEqual(response.status_code, 200)
        data = response.data
        self.assertEqual(data["status"], "ready")
        nodes = {n["name"]: n for n in data["nodes"]}
        calvin, light = nodes["Calvin cycle"], nodes["Light reactions"]
        self.assertEqual(calvin["band"], "weak")
        self.assertGreater(calvin["evidence"], 0)
        self.assertGreater(calvin["level"], light["level"])
        self.assertGreaterEqual(calvin["questions"], 3)
        self.assertEqual(nodes["Glucose"]["band"], "unknown")
        self.assertIn({"source": light["id"], "target": calvin["id"]},
                      [{"source": e["source"], "target": e["target"]} for e in data["edges"]])
        self.assertEqual(data["params"]["p_init"], 0.2)

    def test_course_is_required_and_must_be_owned(self):
        self.assertEqual(self.client.get("/api/learner/map/").status_code, 400)
        stranger = make_user("stranger")
        other = make_course(stranger, code="X 1")
        self.assertEqual(self.client.get("/api/learner/map/", {"course": str(other.pk)}).status_code, 404)
        self.assertEqual(self.client.get("/api/learner/map/", {"course": "nope"}).status_code, 404)
        self.assertIn(APIClient().get("/api/learner/map/", {"course": str(self.course.pk)}).status_code, (401, 403))

    def test_a_course_with_material_but_no_map_is_built_on_first_view(self):
        cache.clear()
        course = make_course(self.user, code="OLD 1")
        make_document(course)
        response = self.client.get("/api/learner/map/", {"course": str(course.pk)})
        # Built inline in tests (LEARNER_BUILD_IN_THREAD off), so the first response already has the map.
        self.assertEqual(response.data["status"], "ready")
        self.assertTrue(response.data["nodes"])


class DiagnosisApiTests(LearnerFixture):
    def test_diagnosis_and_focus(self):
        self.submit([WRONG, WRONG, WRONG, WRONG, 0])
        data = self.client.get("/api/learner/diagnosis/", {"course": str(self.course.pk)}).data
        cause = data["root_causes"][0]
        self.assertEqual(cause["name"], "Light reactions")
        self.assertEqual(cause["kind"], "prerequisite")
        self.assertEqual(data["next_step"]["name"], "Light reactions")
        focus = self.client.get("/api/learner/focus/").data["results"]
        self.assertEqual(focus[0]["course"]["code"], "BIO 101")
        self.assertEqual(focus[0]["next_step"]["reason"], "root_cause")

    def test_concept_detail(self):
        self.submit([WRONG, 0, 0, 0, 0])
        make_deck(self.course, [("Where does the Calvin cycle run?", "Stroma", "")])
        calvin = Concept.objects.get(course=self.course, key="calvin cycle")
        data = self.client.get(f"/api/learner/concepts/{calvin.pk}/").data
        self.assertEqual(data["name"], "Calvin cycle")
        self.assertEqual(data["sources"][0]["page"], 3)
        self.assertIn("Light reactions", [p["name"] for p in data["prerequisites"]])
        self.assertIn("Photosynthesis", [d["name"] for d in data["dependents"]])
        self.assertTrue(data["questions"])
        self.assertEqual(len(data["flashcards"]), 1)
        self.assertGreaterEqual(len(data["history"]), 3)
        self.assertEqual(data["history"][0]["score"], 0.0)
        stranger = APIClient()
        stranger.force_authenticate(make_user("stranger2"))
        self.assertEqual(stranger.get(f"/api/learner/concepts/{calvin.pk}/").status_code, 404)

    def test_concept_references_say_whether_there_is_any_evidence(self):
        """The SPA shows "not tested yet" (never the prior's 20%) for a concept without answers."""
        fresh = self.client.get("/api/learner/diagnosis/", {"course": str(self.course.pk)}).data["next_step"]
        self.assertIsNotNone(fresh)
        self.assertEqual((fresh["band"], fresh["evidence"]), ("unknown", 0))
        self.submit([WRONG, 0, 0, 0, 0])
        calvin = self.concept("calvin cycle")
        data = self.client.get(f"/api/learner/concepts/{calvin.pk}/").data
        self.assertGreater(data["evidence"], 0)
        self.assertNotEqual(data["band"], "unknown")
        refs = data["prerequisites"] + data["dependents"]
        self.assertTrue(refs)
        rows = {m.concept_id: m for m in ConceptMastery.objects.filter(user=self.user, course=self.course)}
        for ref in refs:
            row = rows.get(ref["id"])
            if row is None or not (row.evidence_count or row.inferred_weight):
                self.assertEqual((ref["band"], ref["evidence"]), ("unknown", 0), ref["name"])
            else:
                self.assertNotEqual(ref["band"], "unknown", ref["name"])
                self.assertEqual(ref["evidence"], row.evidence_count, ref["name"])
        step = self.client.get("/api/learner/diagnosis/", {"course": str(self.course.pk)}).data["next_step"]
        self.assertIn(step["band"], {"weak", "learning", "mastered", "unknown"})
        self.assertIn("evidence", step)


class RepairApiTests(LearnerFixture):
    def test_repair_creates_a_quiz_with_cards_and_the_reader_page(self):
        self.submit([WRONG, WRONG, WRONG, WRONG, 0])
        light = Concept.objects.get(course=self.course, key="light reaction")
        response = self.client.post("/api/learner/repair/", {"concept": light.pk}, format="json")
        self.assertEqual(response.status_code, 201, response.content)
        self.assertTrue(response.data["quiz"]["questions"])
        self.assertNotIn("correct_index", response.data["quiz"]["questions"][0])
        self.assertEqual(response.data["reader"]["page"], 2)

    def test_opening_the_repair_again_reuses_its_quiz_until_it_is_taken(self):
        # Two tabs, a double click or a page mounted twice must not pile up identical repair quizzes.
        from datetime import timedelta

        from django.utils import timezone

        from apps.quizzes.models import Quiz, QuizAttempt

        self.submit([WRONG, WRONG, WRONG, WRONG, 0])
        light = Concept.objects.get(course=self.course, key="light reaction")
        first = self.client.post("/api/learner/repair/", {"concept": light.pk}, format="json")
        again = self.client.post("/api/learner/repair/", {"concept": light.pk}, format="json")
        self.assertEqual((first.status_code, again.status_code), (201, 201))
        self.assertEqual(again.data["quiz"]["id"], first.data["quiz"]["id"])
        self.assertEqual(again.data["generated"], 0)
        repairs = Quiz.objects.filter(user=self.user, title__contains="Repair:")
        self.assertEqual(repairs.count(), 1)

        QuizAttempt.objects.create(quiz=repairs.get(), user=self.user, course=self.course)  # taken: the next repair is fresh
        taken = self.client.post("/api/learner/repair/", {"concept": light.pk}, format="json")
        self.assertNotEqual(taken.data["quiz"]["id"], first.data["quiz"]["id"])

        Quiz.objects.filter(pk=taken.data["quiz"]["id"]).update(created_at=timezone.now() - timedelta(hours=2))
        stale = self.client.post("/api/learner/repair/", {"concept": light.pk}, format="json")  # old and untaken: fresh too
        self.assertNotIn(stale.data["quiz"]["id"], {first.data["quiz"]["id"], taken.data["quiz"]["id"]})
        self.assertEqual(Quiz.objects.filter(user=self.user, title__contains="Repair:").count(), 3)

    def test_repair_of_someone_elses_concept_is_404(self):
        other = make_course(make_user("stranger3"), code="Y 1")
        concept = Concept.objects.create(course=other, name="Secret")
        response = self.client.post("/api/learner/repair/", {"concept": concept.pk}, format="json")
        self.assertEqual(response.status_code, 404)
        self.assertEqual(self.client.post("/api/learner/repair/", {"concept": "x"}, format="json").status_code, 400)

    def test_nothing_to_practise_is_a_conflict(self):
        lonely = Concept.objects.create(course=self.course, name="Thylakoid")
        with mock.patch("apps.learner.services._generate_questions", return_value=[]):
            response = self.client.post("/api/learner/repair/", {"concept": lonely.pk}, format="json")
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.data["error"]["code"], "nothing_to_practise")


class RebuildApiTests(LearnerFixture):
    def test_rebuild_is_queued(self):
        cache.clear()
        response = self.client.post("/api/learner/rebuild/", {"course": str(self.course.pk)}, format="json")
        self.assertEqual(response.status_code, 202)
        self.assertTrue(response.data["queued"])
        self.assertEqual(ConceptMap.objects.get(course=self.course).status, "ready")

    def test_rebuild_needs_material_and_ownership(self):
        empty = make_course(self.user, code="E 9")
        self.assertEqual(self.client.post("/api/learner/rebuild/", {"course": str(empty.pk)},
                                          format="json").status_code, 409)
        other = make_course(make_user("stranger4"), code="Z 1")
        self.assertEqual(self.client.post("/api/learner/rebuild/", {"course": str(other.pk)},
                                          format="json").status_code, 404)

    @mock.patch.object(LearnerRebuildThrottle, "THROTTLE_RATES", {"learner_rebuild": "2/hour"})
    def test_rebuild_is_throttled(self):
        cache.clear()
        codes = [self.client.post("/api/learner/rebuild/", {"course": str(self.course.pk)}, format="json").status_code
                 for _ in range(3)]
        self.assertEqual(codes[-1], 429)
