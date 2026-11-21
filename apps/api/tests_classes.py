"""Class mode at the course API: members read, owners change, strangers see nothing,
and nobody sees anybody else's activity (docs/superpowers/specs/2026-11-21-class-mode-design.md)."""

from __future__ import annotations

from unittest import mock

from django.core.cache import cache
from django.test import TestCase
from rest_framework.test import APIClient

from apps.chat.models import ChatSession, Message
from apps.courses import access
from apps.courses.models import Course, CourseMembership
from apps.learner.tests.factories import make_course, make_user
from apps.quizzes.models import Quiz


def client_for(user):
    client = APIClient()
    client.force_authenticate(user)
    return client


class ClassApiTests(TestCase):
    def setUp(self):
        cache.clear()
        self.owner, self.member, self.stranger = make_user("owner"), make_user("member"), make_user("stranger")
        self.course = make_course(self.owner, code="CSE 401", title="Software engineering")
        self.owner_api, self.member_api, self.stranger_api = (client_for(u) for u in (self.owner, self.member, self.stranger))
        self.url = f"/api/courses/{self.course.pk}/"

    def share_and_join(self):
        code = self.owner_api.post(f"{self.url}sharing/").data["join_code"]
        joined = self.member_api.post("/api/classes/join/", {"code": code}, format="json")
        self.assertEqual(joined.status_code, 201, joined.data)
        return code, joined.data

    def test_share_join_and_what_each_side_sees(self):
        self.assertIsNone(self.owner_api.get(self.url).data["join_code"])
        code, joined = self.share_and_join()
        self.assertEqual(len(code), 8)
        self.assertEqual((joined["role"], joined["owner_name"], joined["join_code"]), ("member", "owner", None))

        mine = self.member_api.get("/api/courses/").data
        self.assertEqual([c["id"] for c in mine], [str(self.course.pk)])
        self.assertEqual(self.member_api.get(self.url).status_code, 200)
        owner_view = self.owner_api.get(self.url).data
        self.assertEqual((owner_view["role"], owner_view["join_code"], owner_view["member_count"]), ("owner", code, 1))
        self.assertEqual(self.owner_api.get(f"{self.url}members/").data["results"][0]["name"], "member")
        # Strangers and members cannot list members.
        self.assertEqual(self.member_api.get(f"{self.url}members/").status_code, 404)

    def test_members_never_change_the_course(self):
        self.share_and_join()
        for method, path, body in (
            ("patch", self.url, {"title": "Hacked"}),
            ("put", self.url, {"code": "X", "title": "Hacked"}),
            ("delete", self.url, None),
            ("post", f"{self.url}archive/", None),
            ("post", f"{self.url}sharing/", None),
            ("delete", f"{self.url}sharing/", None),
            ("delete", f"{self.url}members/{self.member.pk}/", None),
        ):
            response = getattr(self.member_api, method)(path, body, format="json")
            self.assertEqual(response.status_code, 404, f"{method} {path}")
        self.course.refresh_from_db()
        self.assertEqual(self.course.title, "Software engineering")
        self.assertTrue(Course.objects.filter(pk=self.course.pk).exists())

    def test_strangers_get_404_everywhere(self):
        code, _ = self.share_and_join()
        for path in (self.url, f"{self.url}statistics/", f"{self.url}members/"):
            self.assertEqual(self.stranger_api.get(path).status_code, 404, path)
        self.assertEqual(self.stranger_api.post(f"{self.url}leave/").status_code, 404)
        self.assertEqual(self.stranger_api.get("/api/courses/").data, [])

    def test_nobody_sees_anybody_elses_activity(self):
        self.share_and_join()
        for user, n in ((self.owner, 2), (self.member, 1)):
            for i in range(n):
                Quiz.objects.create(user=user, course=self.course, title=f"{user.username} quiz {i}")
            session = ChatSession.objects.create(user=user, course=self.course, title="chat")
            Message.objects.create(session=session, role="user", content="question")
        for api, quizzes in ((self.owner_api, 2), (self.member_api, 1)):
            self.assertEqual(api.get(self.url).data["quiz_count"], quizzes)
            stats = api.get(f"{self.url}statistics/").data
            self.assertEqual((stats["quizzes"], stats["questions_asked"]), (quizzes, 1))

    def test_leave_remove_and_stop_sharing_end_access(self):
        code, _ = self.share_and_join()
        self.assertEqual(self.member_api.post(f"{self.url}leave/").status_code, 204)
        self.assertEqual(self.member_api.get(self.url).status_code, 404)
        self.member_api.post("/api/classes/join/", {"code": code}, format="json")
        self.assertEqual(self.owner_api.delete(f"{self.url}members/{self.member.pk}/").status_code, 204)
        self.assertEqual(self.member_api.get(self.url).status_code, 404)
        self.member_api.post("/api/classes/join/", {"code": code}, format="json")
        stopped = self.owner_api.delete(f"{self.url}sharing/").data
        self.assertEqual((stopped["join_code"], stopped["removed"]), (None, 1))
        self.assertEqual(self.member_api.get(self.url).status_code, 404)
        self.assertEqual(self.member_api.post("/api/classes/join/", {"code": code}, format="json").status_code, 404)

    def test_join_errors_and_the_owner_cannot_leave(self):
        code, _ = self.share_and_join()
        bad = self.stranger_api.post("/api/classes/join/", {"code": "AAAA2222"}, format="json")
        self.assertEqual((bad.status_code, bad.data["error"]["code"]), (404, "not_found"))
        own = self.owner_api.post("/api/classes/join/", {"code": code}, format="json")
        self.assertEqual(own.data["error"]["code"], "own_course")
        self.assertEqual(self.owner_api.post(f"{self.url}leave/").data["error"]["code"], "own_course")

    def test_joining_is_rate_limited(self):
        from apps.api.views_courses import ClassJoinThrottle

        with mock.patch.object(ClassJoinThrottle, "rate", "3/hour", create=True):
            codes = [self.stranger_api.post("/api/classes/join/", {"code": f"AAAA222{i}"}, format="json").status_code
                     for i in range(5)]
        self.assertEqual(codes[:3], [404, 404, 404])
        self.assertEqual(codes[3:], [429, 429])

    def test_the_owner_still_does_everything(self):
        self.share_and_join()
        self.assertEqual(self.owner_api.patch(self.url, {"title": "SE"}, format="json").status_code, 200)
        self.assertEqual(self.owner_api.post(f"{self.url}archive/").status_code, 200)
        self.assertEqual(self.owner_api.delete(self.url).status_code, 204)
        self.assertFalse(CourseMembership.objects.exists())
