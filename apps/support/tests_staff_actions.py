"""The admin console's account actions and announcements (``/api/staff/``).

``set_limits`` (a student's daily AI limits), ``make_staff`` / ``remove_staff``
(superusers only), ``delete_account`` (typed confirmation; staff accounts by
superusers only) and ``POST /api/staff/announcements/``. Every change is
audited; a refused one changes and audits nothing.
"""

from __future__ import annotations

from django.contrib.auth import get_user_model
from django.test import override_settings

from apps.chat.models import ChatSession
from apps.core.models import AIQuotaOverride
from apps.courses.models import Course
from apps.documents.models import Document
from apps.notifications.models import Announcement, Notification

from .models import StaffAuditLog
from .tests_staff_api import StaffApiBase, make_document

User = get_user_model()


class ActionBase(StaffApiBase):
    def action(self, user, name, **extra):
        return self.client.post(f"/api/staff/users/{user.pk}/action/", {"action": name, **extra}, format="json")

    def as_superuser(self):
        boss = User.objects.create_superuser(username="boss", email="boss@test.com", password="StrongPass123!")
        self.client.force_authenticate(boss)
        return boss


@override_settings(AI_DAILY_QUESTION_LIMIT=50, AI_DAILY_GENERATION_LIMIT=20)
class SetLimitsTests(ActionBase):
    def test_staff_set_and_clear_a_students_daily_limits(self):
        response = self.action(self.student, "set_limits", daily_question_limit=100, daily_generation_limit=5,
                               reason="Exam week")
        self.assertEqual(response.status_code, 200, response.content)
        override = AIQuotaOverride.objects.get(user=self.student)
        self.assertEqual((override.daily_question_limit, override.daily_generation_limit), (100, 5))
        self.assertEqual(override.reason, "Exam week")
        self.assertEqual(override.updated_by, self.staff)
        limits = response.data["user"]["ai_limits"]
        self.assertEqual((limits["daily_question_limit"], limits["default_question_limit"]), (100, 50))
        self.assertEqual(response.data["user"]["quota"]["questions_limit"], 100)
        entry = StaffAuditLog.objects.get()
        self.assertEqual(entry.action, "user.set_limits")
        self.assertEqual(entry.metadata["after"], {"daily_question_limit": 100, "daily_generation_limit": 5})

        # null = back to the site default
        response = self.action(self.student, "set_limits", daily_question_limit=None)
        self.assertEqual(response.status_code, 200, response.content)
        self.assertIn("the site default (50)", response.data["detail"])
        self.assertEqual(response.data["user"]["quota"]["questions_limit"], 50)
        self.assertEqual(AIQuotaOverride.objects.get(user=self.student).daily_generation_limit, 5)  # untouched

    def test_limits_are_validated(self):
        for extra in ({}, {"daily_question_limit": -1}, {"daily_question_limit": 10001},
                      {"daily_generation_limit": "lots"}):
            with self.subTest(extra=extra):
                self.assertEqual(self.action(self.student, "set_limits", **extra).status_code, 400)
        self.assertFalse(AIQuotaOverride.objects.exists())
        self.assertFalse(StaffAuditLog.objects.exists())

    def test_the_user_detail_shows_the_quota_as_numbers(self):
        # The console's "AI quota" panel never showed: the quota was sent as the dataclass's text.
        data = self.client.get(f"/api/staff/users/{self.student.pk}/").data
        self.assertIsInstance(data["quota"], dict)
        self.assertEqual(data["quota"]["questions_limit"], 50)
        self.assertEqual(data["ai_limits"]["daily_question_limit"], None)


class StaffRoleTests(ActionBase):
    def test_only_a_superuser_changes_who_is_staff(self):
        self.assertEqual(self.action(self.student, "make_staff").status_code, 403)
        self.student.refresh_from_db()
        self.assertFalse(self.student.is_staff)
        self.assertFalse(StaffAuditLog.objects.exists())

        self.as_superuser()
        self.assertEqual(self.action(self.student, "make_staff").status_code, 200)
        self.student.refresh_from_db()
        self.assertTrue(self.student.is_staff)
        self.assertEqual(self.action(self.student, "make_staff").status_code, 400)  # already staff
        self.assertEqual(self.action(self.student, "remove_staff").status_code, 200)
        self.student.refresh_from_db()
        self.assertFalse(self.student.is_staff)
        self.assertEqual(list(StaffAuditLog.objects.order_by("created_at", "pk").values_list("action", flat=True)),
                         ["user.make_staff", "user.remove_staff"])

    def test_no_change_to_oneself_a_superuser_or_an_inactive_account(self):
        boss = self.as_superuser()
        other_boss = User.objects.create_superuser(username="boss2", email="b2@test.com", password="StrongPass123!")
        self.assertEqual(self.action(boss, "remove_staff").status_code, 400)
        self.assertEqual(self.action(other_boss, "remove_staff").status_code, 403)
        self.student.is_active = False
        self.student.save(update_fields=["is_active"])
        self.assertEqual(self.action(self.student, "make_staff").status_code, 400)
        self.assertEqual(self.action(self.student, "remove_staff").status_code, 400)  # not staff
        self.assertFalse(StaffAuditLog.objects.exists())

    def test_the_overview_says_whether_the_viewer_is_a_superuser(self):
        self.assertFalse(self.client.get("/api/staff/overview/").data["features"]["superuser"])
        self.as_superuser()
        self.assertTrue(self.client.get("/api/staff/overview/").data["features"]["superuser"])


class DeleteAccountTests(ActionBase):
    def setUp(self):
        super().setUp()
        self.course = Course.objects.create(owner=self.student, code="C1", title="Course")
        make_document(self.student, self.course, Document.Status.FAILED, "a")
        ChatSession.objects.create(user=self.student, course=self.course, title="Chat")

    def test_deleting_needs_the_username_typed_and_removes_everything(self):
        for confirm in ("", "Student", "someone"):
            with self.subTest(confirm=confirm):
                self.assertEqual(self.action(self.student, "delete_account", confirm=confirm).status_code, 400)
        self.assertTrue(User.objects.filter(pk=self.student.pk).exists())

        with self.captureOnCommitCallbacks(execute=True):
            response = self.action(self.student, "delete_account", confirm="student")
        self.assertEqual(response.status_code, 200, response.content)
        self.assertTrue(response.data["deleted"])
        self.assertIsNone(response.data["user"])
        self.assertFalse(User.objects.filter(pk=self.student.pk).exists())
        self.assertFalse(Course.objects.filter(pk=self.course.pk).exists())
        self.assertFalse(Document.objects.filter(owner_id=self.student.pk).exists())
        self.assertFalse(ChatSession.objects.filter(user_id=self.student.pk).exists())
        # The audit entry stays readable after the account is gone.
        entry = StaffAuditLog.objects.get(action="user.delete_account")
        self.assertEqual(entry.target_repr, str(self.student))
        self.assertEqual((entry.metadata["courses"], entry.metadata["documents"], entry.metadata["chats"]), (1, 1, 1))
        self.assertEqual(entry.actor, self.staff)

    def test_who_may_be_deleted(self):
        boss = User.objects.create_superuser(username="boss", email="boss@test.com", password="StrongPass123!")
        peer = User.objects.create_user(username="peer", email="peer@test.com", password="StrongPass123!", is_staff=True)
        self.assertEqual(self.action(self.staff, "delete_account", confirm="staffer").status_code, 400)  # oneself
        self.assertEqual(self.action(boss, "delete_account", confirm="boss").status_code, 403)
        self.assertEqual(self.action(peer, "delete_account", confirm="peer").status_code, 403)  # staff: superuser only
        self.assertEqual(User.objects.filter(username__in=["staffer", "boss", "peer"]).count(), 3)
        self.assertFalse(StaffAuditLog.objects.exists())

        self.client.force_authenticate(boss)
        self.assertEqual(self.action(peer, "delete_account", confirm="peer").status_code, 200)
        self.assertFalse(User.objects.filter(username="peer").exists())

    def test_a_student_cannot_delete_anyone(self):
        other = User.objects.create_user(username="other", email="o@test.com", password="StrongPass123!")
        self.client.force_authenticate(self.student)
        self.assertEqual(self.action(other, "delete_account", confirm="other").status_code, 403)
        self.assertTrue(User.objects.filter(pk=other.pk).exists())


class AnnouncementTests(StaffApiBase):
    URL = "/api/staff/announcements/"

    def setUp(self):
        super().setUp()
        self.second = User.objects.create_user(username="second", email="s2@test.com", password="StrongPass123!")
        self.gone = User.objects.create_user(username="gone", email="g@test.com", password="StrongPass123!",
                                             is_active=False)

    def send(self, **body):
        return self.client.post(self.URL, {"title": "Exam timetable", "body": "Finals start on 5 January.", **body},
                                format="json")

    def test_an_announcement_reaches_every_active_student_once(self):
        response = self.send(url="#/planner")
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(response.data["detail"], "Sent to 2 students.")
        notes = Notification.objects.filter(kind=Notification.Kind.SYSTEM)
        self.assertEqual(set(notes.values_list("user__username", flat=True)), {"student", "second"})
        note = notes.get(user=self.student)
        self.assertEqual((note.title, note.body, note.url), ("Exam timetable", "Finals start on 5 January.", "#/planner"))
        self.assertIsNone(note.read_at)
        self.assertEqual((note.email_status, note.push_status), ("none", "none"))
        announcement = Announcement.objects.get()
        self.assertEqual((announcement.recipients, announcement.created_by_repr), (2, "staffer"))
        entry = StaffAuditLog.objects.get()
        self.assertEqual((entry.action, entry.metadata["recipients"]), ("announcement.send", 2))
        self.assertEqual(self.client.get(self.URL).data["results"][0]["title"], "Exam timetable")
        # The student sees it in their own inbox.
        self.client.force_authenticate(self.student)
        inbox = self.client.get("/api/notifications/")
        self.assertEqual(inbox.status_code, 200)
        self.assertIn("Exam timetable", inbox.content.decode())

    def test_everyone_includes_staff(self):
        self.assertEqual(self.send(audience="everyone").data["detail"], "Sent to 3 users.")
        self.assertTrue(Notification.objects.filter(user=self.staff).exists())
        self.assertFalse(Notification.objects.filter(user=self.gone).exists())

    def test_announcements_are_validated_and_staff_only(self):
        for body in ({"title": ""}, {"title": "x" * 121}, {"url": "https://evil.example"}, {"audience": "teachers"}):
            with self.subTest(body=body):
                self.assertEqual(self.send(**body).status_code, 400)
        self.client.force_authenticate(self.student)
        self.assertEqual(self.send().status_code, 403)
        self.assertEqual(self.client.get(self.URL).status_code, 403)
        self.assertFalse(Notification.objects.exists())
        self.assertFalse(Announcement.objects.exists())


class ProfileRoleTests(ActionBase):
    """The SPA's shell picks the admin menu from the profile's is_staff / is_superuser."""

    def test_the_profile_says_whether_the_account_is_a_superuser_and_nobody_can_set_it(self):
        self.assertFalse(self.client.get("/api/auth/profile/").data["is_superuser"])
        self.client.force_authenticate(self.student)
        response = self.client.patch("/api/auth/profile/", {"is_superuser": True, "is_staff": True}, format="json")
        self.assertEqual(response.status_code, 200, response.content)
        self.student.refresh_from_db()
        self.assertEqual((self.student.is_superuser, self.student.is_staff), (False, False))
        self.as_superuser()
        self.assertTrue(self.client.get("/api/auth/profile/").data["is_superuser"])
