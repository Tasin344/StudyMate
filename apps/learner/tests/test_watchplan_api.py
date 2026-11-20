"""Watch plan API: /api/learner/watch-plan/ and its item actions (owner only)."""

from __future__ import annotations

from unittest import mock

from django.test import TestCase, override_settings
from django.urls import reverse
from rest_framework.test import APIClient

from apps.documents.youtube import TranscriptUnavailable
from apps.learner.models import Concept, MasteryEvent
from apps.learner.tests.factories import make_course, make_user
from apps.learner.tests.test_watchplan import fake_suggest, video
from apps.quizzes.models import Quiz

PLAN_URL = reverse("api:learner-watch-plan")


def item_url(item_id, action):
    return reverse("api:learner-watch-item", args=[item_id, action])


@override_settings(WATCH_PLAN_SIZE=2)
class WatchPlanApiTests(TestCase):
    def setUp(self):
        self.user = make_user()
        self.course = make_course(self.user, code="CSE 483", title="Blockchain")
        self.pow = Concept.objects.create(course=self.course, name="Proof of work", key="proof of work", order=0)
        self.hash = Concept.objects.create(course=self.course, name="Hash functions", key="hash functions", order=1)
        MasteryEvent.objects.create(user=self.user, concept=self.pow, course=self.course,
                                    source=MasteryEvent.Source.QUIZ, score=0.0)
        self.client = APIClient()
        self.client.force_authenticate(self.user)
        suggest, self.searched = fake_suggest({
            "Proof of work": [video("aaaaaaaaaaa", "Proof of work explained"), video("bbbbbbbbbbb", "Proof of work, simply")],
            "Hash functions": [video("ccccccccccc", "Hash functions explained")],
        })
        for target, value in (("apps.learner.watchplan.suggest_videos", mock.Mock(side_effect=suggest)),
                              ("apps.learner.watchplan._exam_risk", mock.Mock(return_value={}))):
            patcher = mock.patch(target, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def build(self):
        response = self.client.post(PLAN_URL, {"course": str(self.course.id)}, format="json")
        self.assertEqual(response.status_code, 201, response.data)
        return response.data["plan"]

    def test_before_building_there_is_no_plan_but_the_topics_are_listed(self):
        response = self.client.get(PLAN_URL, {"course": str(self.course.id)})
        self.assertEqual(response.status_code, 200)
        self.assertIsNone(response.data["plan"])
        self.assertEqual([t["name"] for t in response.data["topics"]], ["Proof of work", "Hash functions"])
        self.assertEqual(self.searched, [], "opening the page searches nothing")

    def test_building_a_plan(self):
        plan = self.build()
        self.assertEqual([i["topic"] for i in plan["items"]], ["Proof of work", "Hash functions"])
        first = plan["items"][0]
        self.assertEqual(first["reason"]["kind"], "missed")
        self.assertEqual(first["video"]["title"], "Proof of work explained")
        self.assertEqual(first["watch_url"], "https://www.youtube.com/watch?v=aaaaaaaaaaa")
        self.assertEqual(first["status"], "todo")
        self.assertEqual(plan["progress"], {"done": 0, "total": 2, "minutes": 20})
        again = self.client.get(PLAN_URL, {"course": str(self.course.id)}).data
        self.assertEqual(again["plan"]["id"], plan["id"])
        self.assertTrue(next(t for t in again["topics"] if t["name"] == "Proof of work")["in_plan"])

    def test_item_actions(self):
        item = self.build()["items"][0]
        watched = self.client.post(item_url(item["id"], "watched"))
        self.assertEqual(watched.status_code, 200)
        self.assertEqual(watched.data["item"]["status"], "watched")

        swapped = self.client.post(item_url(item["id"], "swap"))
        self.assertEqual(swapped.data["item"]["video"]["title"], "Proof of work, simply")

        segments = [{"start": 75.0, "end": 90.0, "text": "proof of work means miners search for a nonce"}]
        with mock.patch("apps.learner.watchplan.fetch_youtube_segments", return_value=segments):
            moment = self.client.post(item_url(item["id"], "moment"))
        self.assertEqual(moment.status_code, 200)
        self.assertEqual(moment.data["item"]["moment"]["start"], 75)
        self.assertTrue(moment.data["item"]["watch_url"].endswith("&t=75s"))

        quiz = Quiz.objects.create(user=self.user, course=self.course, title="Repair: Proof of work")
        with mock.patch("apps.learner.watchplan.services.create_repair_session",
                        return_value={"quiz": quiz, "generated": 0, "flashcards": [], "due_cards": 0, "reader": None}):
            check = self.client.post(item_url(item["id"], "check"))
        self.assertEqual(check.status_code, 201)
        self.assertEqual(check.data["quiz"]["id"], str(quiz.id))

    def test_captions_out_of_reach_say_so_plainly(self):
        item = self.build()["items"][0]
        failure = TranscriptUnavailable("YouTube couldn't be reached just now. Please try again in a moment.",
                                        code="youtube_unreachable")
        with mock.patch("apps.learner.watchplan.fetch_youtube_segments", side_effect=failure):
            response = self.client.post(item_url(item["id"], "moment"))
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.data["error"]["code"], "youtube_unreachable")
        self.assertIn("try again", response.data["error"]["message"])

    def test_a_video_without_the_concept_in_its_captions_says_watch_from_the_start(self):
        item = self.build()["items"][0]
        with mock.patch("apps.learner.watchplan.fetch_youtube_segments",
                        return_value=[{"start": 0.0, "end": 5.0, "text": "welcome to my channel"}]):
            response = self.client.post(item_url(item["id"], "moment"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["item"]["moment"], {"found": False})
        self.assertEqual(response.data["item"]["watch_url"], "https://www.youtube.com/watch?v=aaaaaaaaaaa")

    def test_nothing_to_check_yet(self):
        from apps.learner.services import RepairUnavailable

        item = self.build()["items"][0]
        with mock.patch("apps.learner.watchplan.services.create_repair_session", side_effect=RepairUnavailable(1)):
            response = self.client.post(item_url(item["id"], "check"))
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.data["error"]["code"], "nothing_to_practise")

    def test_other_students_cannot_see_or_touch_a_plan(self):
        item = self.build()["items"][0]
        other = APIClient()
        other.force_authenticate(make_user("other"))
        self.assertEqual(other.get(PLAN_URL, {"course": str(self.course.id)}).status_code, 404)
        self.assertEqual(other.post(PLAN_URL, {"course": str(self.course.id)}, format="json").status_code, 404)
        for action in ("watched", "swap", "moment", "check"):
            self.assertEqual(other.post(item_url(item["id"], action)).status_code, 404, action)

    def test_unknown_action_and_bad_input(self):
        item = self.build()["items"][0]
        self.assertEqual(self.client.post(item_url(item["id"], "delete")).status_code, 404)
        self.assertEqual(self.client.get(PLAN_URL).status_code, 400)
        self.assertEqual(self.client.post(PLAN_URL, {"course": "nope"}, format="json").status_code, 400)

    def test_a_course_without_concepts_explains_what_to_do(self):
        empty = make_course(self.user, code="MATH 101", title="Calculus")
        response = self.client.post(PLAN_URL, {"course": str(empty.id)}, format="json")
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.data["error"]["code"], "no_topics")

    def test_requires_sign_in(self):
        self.assertIn(APIClient().get(PLAN_URL, {"course": str(self.course.id)}).status_code, (401, 403))
