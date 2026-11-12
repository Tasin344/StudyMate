"""Study groups: membership, permissions, sharing into a group and the weekly leaderboard."""

from __future__ import annotations

from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from apps.core.models import UsageEvent
from apps.courses.models import Course
from apps.quizzes.models import FlashcardDeck, GroupShare, Question, Quiz, QuizAttempt, StudyGroup, StudyGroupMembership

User = get_user_model()


class StudyGroupTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.owner = User.objects.create_user("gina", "gina@example.com", "pw-12345678", first_name="Gina")
        self.member = User.objects.create_user("hugo", "hugo@example.com", "pw-12345678", first_name="Hugo")
        self.outsider = User.objects.create_user("ivan", "ivan@example.com", "pw-12345678")
        self.as_user(self.owner)
        response = self.client.post("/api/groups/", {"name": "Biology crew"}, format="json")
        self.assertEqual(response.status_code, 201, response.content)
        self.group = StudyGroup.objects.get(pk=response.json()["id"])
        self.as_user(self.member)
        self.assertEqual(self.client.post("/api/groups/join/", {"code": self.group.invite_code.lower()}, format="json").status_code, 200)

    def as_user(self, user):
        self.client.force_authenticate(user)

    def url(self, suffix=""):
        return f"/api/groups/{self.group.id}/{suffix}"

    def test_create_list_and_join(self):
        self.as_user(self.owner)
        groups = self.client.get("/api/groups/").json()
        self.assertEqual([(g["name"], g["role"], g["member_count"]) for g in groups], [("Biology crew", "owner", 2)])
        self.as_user(self.member)
        # Joining twice is harmless.
        self.assertEqual(self.client.post("/api/groups/join/", {"code": f" {self.group.invite_code} "}, format="json").status_code, 200)
        self.assertEqual(StudyGroupMembership.objects.filter(group=self.group).count(), 2)
        self.assertEqual(self.client.post("/api/groups/join/", {"code": "NOPE1234"}, format="json").status_code, 404)
        self.assertEqual(self.client.post("/api/groups/", {"name": "  "}, format="json").status_code, 400)

    @override_settings(STUDY_GROUP_MAX_MEMBERS=2, STUDY_GROUPS_PER_USER=1)
    def test_limits(self):
        self.as_user(self.outsider)
        response = self.client.post("/api/groups/join/", {"code": self.group.invite_code}, format="json")
        self.assertEqual(response.status_code, 400)
        self.as_user(self.owner)
        self.assertEqual(self.client.post("/api/groups/", {"name": "Second"}, format="json").status_code, 400)

    def test_non_members_get_404(self):
        self.as_user(self.outsider)
        for method, suffix in (("get", ""), ("get", "leaderboard/"), ("post", "leave/"), ("post", "shares/"), ("post", "regenerate-code/")):
            response = getattr(self.client, method)(self.url(suffix), {}, format="json")
            self.assertEqual(response.status_code, 404, (method, suffix))
        self.assertNotIn("Biology crew", str(self.client.get("/api/groups/").json()))

    def test_detail_lists_members_without_emails(self):
        self.as_user(self.member)
        body = self.client.get(self.url()).json()
        self.assertEqual([(m["name"], m["role"]) for m in body["members"]], [("Gina", "owner"), ("Hugo", "member")])
        self.assertEqual(body["invite_code"], self.group.invite_code)
        self.assertNotIn("@example.com", str(body))

    def test_owner_only_actions(self):
        self.as_user(self.member)
        self.assertEqual(self.client.post(self.url("regenerate-code/")).status_code, 403)
        self.assertEqual(self.client.delete(self.url(f"members/{self.owner.id}/")).status_code, 403)
        self.as_user(self.owner)
        old = self.group.invite_code
        new = self.client.post(self.url("regenerate-code/")).json()["invite_code"]
        self.assertNotEqual(new, old)
        self.as_user(self.outsider)
        self.assertEqual(self.client.post("/api/groups/join/", {"code": old}, format="json").status_code, 404)
        self.as_user(self.owner)
        self.assertEqual(self.client.delete(self.url(f"members/{self.member.id}/")).status_code, 204)
        self.assertFalse(StudyGroupMembership.objects.filter(group=self.group, user=self.member).exists())
        self.assertEqual(self.client.delete(self.url(f"members/{self.owner.id}/")).status_code, 400)

    def test_leaving_transfers_or_deletes(self):
        self.as_user(self.member)
        self.assertEqual(self.client.post(self.url("leave/")).status_code, 204)
        self.assertEqual(self.client.get(self.url()).status_code, 404)
        self.client.post("/api/groups/join/", {"code": self.group.invite_code}, format="json")
        self.as_user(self.owner)
        self.assertEqual(self.client.post(self.url("leave/")).status_code, 204)
        self.group.refresh_from_db()
        self.assertEqual(self.group.owner, self.member)
        self.assertEqual(StudyGroupMembership.objects.get(group=self.group, user=self.member).role, "owner")
        self.as_user(self.member)
        self.client.post(self.url("leave/"))
        self.assertFalse(StudyGroup.objects.filter(pk=self.group.pk).exists())

    def test_share_into_group_and_import(self):
        course = Course.objects.create(owner=self.owner, code="BIO1", title="Biology")
        quiz = Quiz.objects.create(user=self.owner, course=course, title="Cells quiz")
        Question.objects.create(quiz=quiz, text="Q?", options=["a", "b"], correct_index=1, order=0)
        self.as_user(self.owner)
        response = self.client.post(self.url("shares/"), {"kind": "quiz", "id": str(quiz.id)}, format="json")
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(self.client.post(self.url("shares/"), {"kind": "quiz", "id": str(quiz.id)}, format="json").status_code, 200)
        self.assertEqual(GroupShare.objects.filter(group=self.group).count(), 1)

        self.as_user(self.member)
        other_deck = FlashcardDeck.objects.create(user=self.owner, course=course, title="Not Hugo's")
        self.assertEqual(self.client.post(self.url("shares/"), {"kind": "deck", "id": str(other_deck.id)}, format="json").status_code, 404)
        shares = self.client.get(self.url()).json()["shares"]
        self.assertEqual([(s["title"], s["kind"], s["item_count"], s["shared_by_name"]) for s in shares], [("Cells quiz", "quiz", 1, "Gina")])
        member_course = Course.objects.create(owner=self.member, code="MY1", title="Mine")
        imported = self.client.post(f"/api/shares/{shares[0]['token']}/import/", {"course": str(member_course.id)}, format="json")
        self.assertEqual(imported.status_code, 201)
        # The sharer or the group owner can take it down again; others cannot.
        self.assertEqual(self.client.delete(self.url(f"shares/{shares[0]['id']}/")).status_code, 403)
        self.as_user(self.owner)
        self.assertEqual(self.client.delete(self.url(f"shares/{shares[0]['id']}/")).status_code, 204)

    def test_weekly_leaderboard(self):
        course = Course.objects.create(owner=self.member, code="C1", title="C")
        quiz = Quiz.objects.create(user=self.member, course=course, title="Q")
        for _ in range(2):
            QuizAttempt.objects.create(quiz=quiz, user=self.member, course=course)
        old = QuizAttempt.objects.create(quiz=quiz, user=self.member, course=course)
        QuizAttempt.objects.filter(pk=old.pk).update(completed_at=timezone.now() - timedelta(days=8))
        for _ in range(3):
            UsageEvent.objects.create(user=self.owner, event_type=UsageEvent.EventType.FLASHCARD_REVIEWED)
        UsageEvent.objects.create(user=self.outsider, event_type=UsageEvent.EventType.FLASHCARD_REVIEWED)
        self.as_user(self.owner)
        board = self.client.get(self.url("leaderboard/")).json()
        rows = [(r["name"], r["quizzes_completed"], r["cards_reviewed"], r["rank"]) for r in board["rows"]]
        self.assertEqual(rows, [("Hugo", 2, 0, 1), ("Gina", 0, 3, 2)])
        self.assertIn("week_start", board)

    def test_deleting_the_owner_account_hands_the_group_over(self):
        self.owner.delete()
        self.group.refresh_from_db()
        self.assertEqual(self.group.owner, self.member)
        self.assertEqual(StudyGroupMembership.objects.get(group=self.group, user=self.member).role, "owner")
