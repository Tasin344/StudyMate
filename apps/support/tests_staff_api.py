"""Tests for the staff console API (``/api/staff/``)."""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal
from unittest import mock

from django.contrib.auth import get_user_model
from django.core import mail
from django.core.cache import cache
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from rest_framework.test import APIClient

from apps.core.models import UsageEvent
from apps.courses.models import Course
from apps.documents.models import Document

from .models import StaffAuditLog, SupportTicket

User = get_user_model()

GET_ENDPOINTS = [
    "/api/staff/overview/",
    "/api/staff/usage/",
    "/api/staff/users/",
    "/api/staff/documents/",
    "/api/staff/tickets/",
    "/api/staff/audit/",
]


def make_event(user, cost="0", ai_model="", tokens_in=0, tokens_out=0, ago=None,
               event_type=UsageEvent.EventType.CHAT_QUESTION):
    event = UsageEvent.objects.create(
        user=user, event_type=event_type, ai_model=ai_model,
        tokens_in=tokens_in, tokens_out=tokens_out, cost_usd=Decimal(cost),
    )
    if ago is not None:
        UsageEvent.objects.filter(pk=event.pk).update(created_at=timezone.now() - ago)
    return event


def make_document(owner, course, status=Document.Status.READY, title="Notes"):
    return Document.objects.create(
        owner=owner, course=course, title=title, original_filename=f"{title}.pdf",
        file=f"documents/{title}.pdf", file_type=Document.FileType.PDF, status=status,
    )


class StaffApiBase(TestCase):
    def setUp(self):
        cache.clear()
        self.staff = User.objects.create_user(
            username="staffer", email="staffer@test.com", password="StrongPass123!", is_staff=True
        )
        self.student = User.objects.create_user(
            username="student", email="student@test.com", password="StrongPass123!", full_name="Stu Dent"
        )
        self.client = APIClient()
        self.client.force_authenticate(self.staff)


class StaffPermissionTests(StaffApiBase):
    def test_anonymous_is_rejected_everywhere(self):
        anon = APIClient()
        for url in GET_ENDPOINTS + [f"/api/staff/users/{self.student.pk}/"]:
            with self.subTest(url=url):
                self.assertIn(anon.get(url).status_code, (401, 403))
        response = anon.post(f"/api/staff/users/{self.student.pk}/action/", {"action": "deactivate"}, format="json")
        self.assertIn(response.status_code, (401, 403))

    def test_student_gets_403_everywhere(self):
        client = APIClient()
        client.force_authenticate(self.student)
        for url in GET_ENDPOINTS + [f"/api/staff/users/{self.staff.pk}/"]:
            with self.subTest(url=url):
                self.assertEqual(client.get(url).status_code, 403)
        course = Course.objects.create(owner=self.student, code="C1", title="Course")
        doc = make_document(self.student, course, status=Document.Status.FAILED)
        ticket = SupportTicket.objects.create(user=self.student, subject="Help me", message="Something broke")
        mutations = [
            ("post", f"/api/staff/users/{self.staff.pk}/action/", {"action": "deactivate"}),
            ("post", f"/api/staff/documents/{doc.pk}/reprocess/", {}),
            ("patch", f"/api/staff/tickets/{ticket.pk}/", {"status": "closed"}),
        ]
        for method, url, body in mutations:
            with self.subTest(url=url):
                self.assertEqual(getattr(client, method)(url, body, format="json").status_code, 403)
        self.staff.refresh_from_db()
        self.assertTrue(self.staff.is_active)
        self.assertFalse(StaffAuditLog.objects.exists())

    def test_staff_can_read_everything(self):
        for url in GET_ENDPOINTS:
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 200)


class OverviewAndUsageTests(StaffApiBase):
    def setUp(self):
        super().setUp()
        self.other = User.objects.create_user(username="other", email="other@test.com", password="StrongPass123!")
        # Today: two AI calls (student) + one non-AI event.
        make_event(self.student, cost="0.250000", ai_model="gpt-x", tokens_in=100, tokens_out=50)
        make_event(self.student, cost="0.125000", ai_model="gpt-x", tokens_in=10, tokens_out=5)
        make_event(self.other, event_type=UsageEvent.EventType.LOGIN)
        # Three days ago: one expensive call (other).
        make_event(self.other, cost="1.000000", ai_model="gpt-y", tokens_in=1000, tokens_out=500, ago=timedelta(days=3))
        # Twenty days ago: one call (student).
        make_event(self.student, cost="2.000000", ai_model="gpt-x", tokens_in=7, tokens_out=3, ago=timedelta(days=20))
        # Older than the 30-day window: ignored.
        make_event(self.student, cost="9.000000", ai_model="gpt-x", ago=timedelta(days=45))

        course = Course.objects.create(owner=self.student, code="C1", title="Course")
        make_document(self.student, course, Document.Status.READY, "a")
        make_document(self.student, course, Document.Status.FAILED, "b")
        SupportTicket.objects.create(user=self.student, subject="Open one", message="Please help me")
        SupportTicket.objects.create(user=self.student, subject="Done one", message="Please help me",
                                     status=SupportTicket.Status.RESOLVED)

    def test_overview_numbers(self):
        data = self.client.get("/api/staff/overview/").data
        self.assertEqual(data["users"]["total"], 3)
        self.assertEqual(data["users"]["new_7d"], 3)
        self.assertEqual(data["users"]["active_1d"], 2)  # student + other had events today
        self.assertEqual(data["content"]["courses"], 1)
        self.assertEqual(data["documents"]["total"], 2)
        self.assertEqual(data["documents"]["failed"], 1)
        self.assertEqual(data["documents"]["counts"]["ready"], 1)
        ai = data["ai"]
        self.assertEqual(ai["today"]["calls"], 2)
        self.assertAlmostEqual(ai["today"]["cost_usd"], 0.375)
        self.assertEqual(ai["today"]["tokens"], 165)
        self.assertEqual(ai["last_7d"]["calls"], 3)
        self.assertAlmostEqual(ai["last_7d"]["cost_usd"], 1.375)
        self.assertEqual(ai["last_30d"]["calls"], 4)
        self.assertAlmostEqual(ai["last_30d"]["cost_usd"], 3.375)
        self.assertEqual(data["tickets"]["open"], 1)
        self.assertEqual(data["tickets"]["unresolved"], 1)
        self.assertIn("percent_refused", data["refusals"])
        self.assertIn("checks", data["health"])
        self.assertIn("quota", data["features"])

    def test_usage_series_and_top_users(self):
        data = self.client.get("/api/staff/usage/?days=30").data
        self.assertEqual(data["days"], 30)
        self.assertEqual(len(data["series"]), 30)
        self.assertEqual(data["series"][-1]["date"], timezone.localdate().isoformat())
        self.assertEqual(data["series"][-1]["ai_calls"], 2)
        self.assertEqual(data["series"][-1]["events"], 3)
        self.assertEqual(data["series"][-1]["active_users"], 2)
        self.assertAlmostEqual(sum(d["cost_usd"] for d in data["series"]), 3.375)
        self.assertEqual(sum(d["ai_calls"] for d in data["series"]), 4)
        top = data["top_users"]
        self.assertEqual([u["username"] for u in top], ["student", "other"])
        self.assertAlmostEqual(top[0]["cost_usd"], 2.375)
        self.assertEqual(top[0]["ai_calls"], 3)
        self.assertEqual(data["models"][0]["ai_model"], "gpt-x")

    def test_usage_days_is_clamped_and_validated(self):
        self.assertEqual(len(self.client.get("/api/staff/usage/?days=7").data["series"]), 7)
        self.assertEqual(self.client.get("/api/staff/usage/?days=5000").data["days"], 90)
        self.assertEqual(self.client.get("/api/staff/usage/?days=abc").status_code, 400)


class StaffUsersTests(StaffApiBase):
    def test_list_rows_search_and_ordering(self):
        rich = User.objects.create_user(username="rich", email="rich@test.com", password="StrongPass123!")
        make_event(rich, cost="5", ai_model="m")
        make_event(self.student, cost="1", ai_model="m")
        make_event(self.student, cost="1", ai_model="m", ago=timedelta(days=40))
        course = Course.objects.create(owner=self.student, code="C1", title="Course")
        make_document(self.student, course)

        response = self.client.get("/api/staff/users/?ordering=-cost_30d")
        self.assertEqual(response.status_code, 200)
        rows = response.data["results"]
        self.assertEqual([r["username"] for r in rows][:2], ["rich", "student"])
        row = next(r for r in rows if r["username"] == "student")
        self.assertEqual(row["course_count"], 1)
        self.assertEqual(row["document_count"], 1)
        self.assertEqual(row["ai_calls_30d"], 1)
        self.assertAlmostEqual(row["cost_30d"], 1.0)
        self.assertIs(row["email_verified"], False)
        self.assertIs(row["is_active"], True)
        self.assertNotIn("password", row)

        found = self.client.get("/api/staff/users/?search=Stu Dent").data["results"]
        self.assertEqual([r["username"] for r in found], ["student"])
        found = self.client.get("/api/staff/users/?search=rich@test").data["results"]
        self.assertEqual([r["username"] for r in found], ["rich"])

    def test_list_query_count_does_not_grow_with_users(self):
        def count_queries():
            with CaptureQueriesContext(connection) as ctx:
                self.assertEqual(self.client.get("/api/staff/users/").status_code, 200)
            return len(ctx.captured_queries)

        baseline = count_queries()
        for i in range(6):
            u = User.objects.create_user(username=f"u{i}", email=f"u{i}@test.com", password="StrongPass123!")
            make_event(u, cost="0.1", ai_model="m")
        self.assertEqual(count_queries(), baseline)

    def test_detail_has_usage_and_no_secrets(self):
        make_event(self.student, cost="0.5", ai_model="m", tokens_in=3, tokens_out=4)
        data = self.client.get(f"/api/staff/users/{self.student.pk}/").data
        self.assertEqual(data["username"], "student")
        self.assertEqual(data["ai_30d"]["calls"], 1)
        self.assertEqual(data["ai_30d"]["tokens"], 7)
        self.assertEqual(len(data["recent_events"]), 1)
        self.assertNotIn("password", data)
        self.assertEqual(self.client.get("/api/staff/users/not-a-uuid/").status_code, 404)


class StaffUserActionTests(StaffApiBase):
    def action(self, user, name):
        return self.client.post(f"/api/staff/users/{user.pk}/action/", {"action": name}, format="json")

    def test_deactivate_and_reactivate_write_audit_rows(self):
        response = self.action(self.student, "deactivate")
        self.assertEqual(response.status_code, 200, response.content)
        self.student.refresh_from_db()
        self.assertFalse(self.student.is_active)
        self.assertFalse(response.data["user"]["is_active"])
        entry = StaffAuditLog.objects.get()
        self.assertEqual(entry.actor, self.staff)
        self.assertEqual(entry.action, "user.deactivate")
        self.assertEqual(entry.target_id, str(self.student.pk))
        self.assertEqual(entry.target_type, "accounts.user")

        self.assertEqual(self.action(self.student, "deactivate").status_code, 400)
        self.assertEqual(self.action(self.student, "reactivate").status_code, 200)
        self.student.refresh_from_db()
        self.assertTrue(self.student.is_active)
        self.assertEqual(
            list(StaffAuditLog.objects.order_by("created_at", "pk").values_list("action", flat=True)),
            ["user.deactivate", "user.reactivate"],
        )

    def test_cannot_deactivate_self_superuser_or_other_staff(self):
        boss = User.objects.create_superuser(username="boss", email="boss@test.com", password="StrongPass123!")
        peer = User.objects.create_user(username="peer", email="peer@test.com", password="StrongPass123!", is_staff=True)
        self.assertEqual(self.action(self.staff, "deactivate").status_code, 400)
        self.assertEqual(self.action(boss, "deactivate").status_code, 403)
        self.assertEqual(self.action(peer, "deactivate").status_code, 403)
        for u in (self.staff, boss, peer):
            u.refresh_from_db()
            self.assertTrue(u.is_active)
        self.assertFalse(StaffAuditLog.objects.exists())

    def test_superuser_may_deactivate_staff(self):
        boss = User.objects.create_superuser(username="boss", email="boss@test.com", password="StrongPass123!")
        self.client.force_authenticate(boss)
        self.assertEqual(self.action(self.staff, "deactivate").status_code, 200)

    def test_unknown_action_is_rejected(self):
        self.assertEqual(self.action(self.student, "impersonate").status_code, 400)
        self.assertEqual(self.client.post(f"/api/staff/users/{self.student.pk}/action/", {}, format="json").status_code, 400)

    def test_resend_verification(self):
        response = self.action(self.student, "resend_verification")
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ["student@test.com"])
        self.assertEqual(StaffAuditLog.objects.get().action, "user.resend_verification")

        make_event(self.student, event_type=UsageEvent.EventType.EMAIL_VERIFIED)
        self.assertEqual(self.action(self.student, "resend_verification").status_code, 400)
        self.assertEqual(len(mail.outbox), 1)

    def test_reset_quota_when_unavailable(self):
        with mock.patch("apps.api.views_staff.quota_api", return_value=None):
            self.assertEqual(self.action(self.student, "reset_quota").status_code, 400)
        self.assertFalse(StaffAuditLog.objects.exists())

    def test_reset_quota_when_available(self):
        reset = mock.Mock()
        status = mock.Mock(return_value={"used": 0, "limit": 50})
        with mock.patch("apps.api.views_staff.quota_api", return_value=(status, reset)):
            response = self.action(self.student, "reset_quota")
        self.assertEqual(response.status_code, 200, response.content)
        reset.assert_called_once()
        self.assertEqual(reset.call_args.args[0], self.student)
        self.assertEqual(StaffAuditLog.objects.get().action, "user.reset_quota")


class StaffDocumentTests(StaffApiBase):
    def setUp(self):
        super().setUp()
        self.course = Course.objects.create(owner=self.student, code="C1", title="Course")
        self.failed = make_document(self.student, self.course, Document.Status.FAILED, "failed")
        self.fresh = make_document(self.student, self.course, Document.Status.PROCESSING, "fresh")
        self.stuck = make_document(self.student, self.course, Document.Status.PENDING, "stuck")
        Document.objects.filter(pk=self.stuck.pk).update(updated_at=timezone.now() - timedelta(hours=2))
        self.ready = make_document(self.student, self.course, Document.Status.READY, "ready")

    def test_filters(self):
        failed = self.client.get("/api/staff/documents/?status=failed").data["results"]
        self.assertEqual([d["title"] for d in failed], ["failed"])
        self.assertEqual(failed[0]["owner"]["username"], "student")
        stuck = self.client.get("/api/staff/documents/?status=stuck").data["results"]
        self.assertEqual([d["title"] for d in stuck], ["stuck"])
        self.assertEqual(self.client.get("/api/staff/documents/?status=ready").status_code, 400)

    def test_reprocess_requeues_and_audits(self):
        with mock.patch("apps.api.views_staff.enqueue_processing") as enqueue:
            response = self.client.post(f"/api/staff/documents/{self.failed.pk}/reprocess/")
        self.assertEqual(response.status_code, 202, response.content)
        enqueue.assert_called_once()
        self.assertEqual(enqueue.call_args.args[0].pk, self.failed.pk)
        self.failed.refresh_from_db()
        self.assertEqual(self.failed.status, Document.Status.PENDING)
        entry = StaffAuditLog.objects.get()
        self.assertEqual(entry.action, "document.reprocess")
        self.assertEqual(entry.target_id, str(self.failed.pk))
        self.assertEqual(entry.metadata["previous_status"], "failed")

    def test_reprocess_rejects_healthy_documents(self):
        with mock.patch("apps.api.views_staff.enqueue_processing") as enqueue:
            self.assertEqual(self.client.post(f"/api/staff/documents/{self.ready.pk}/reprocess/").status_code, 400)
            self.assertEqual(self.client.post(f"/api/staff/documents/{self.fresh.pk}/reprocess/").status_code, 400)
            self.assertEqual(self.client.post(f"/api/staff/documents/{self.stuck.pk}/reprocess/").status_code, 202)
        self.assertEqual(enqueue.call_count, 1)


class StaffTicketTests(StaffApiBase):
    def setUp(self):
        super().setUp()
        self.ticket = SupportTicket.objects.create(
            user=self.student, category="bug", subject="Upload fails", message="The upload spinner never ends."
        )
        SupportTicket.objects.create(user=self.student, subject="Old", message="Old message here",
                                     status=SupportTicket.Status.CLOSED)

    def test_list_and_filter(self):
        rows = self.client.get("/api/staff/tickets/?status=open").data["results"]
        self.assertEqual([r["id"] for r in rows], [self.ticket.pk])
        self.assertEqual(rows[0]["user"]["email"], "student@test.com")
        rows = self.client.get("/api/staff/tickets/?search=spinner").data["results"]
        self.assertEqual([r["id"] for r in rows], [self.ticket.pk])
        self.assertEqual(len(self.client.get("/api/staff/tickets/").data["results"]), 2)

    def test_reply_emails_user_and_audits(self):
        response = self.client.patch(
            f"/api/staff/tickets/{self.ticket.pk}/",
            {"staff_reply": "Fixed in today's release & deployed.", "status": "resolved"},
            format="json",
        )
        self.assertEqual(response.status_code, 200, response.content)
        self.assertTrue(response.data["email_sent"])
        self.ticket.refresh_from_db()
        self.assertEqual(self.ticket.status, "resolved")
        self.assertEqual(self.ticket.replied_by, self.staff)
        self.assertIsNotNone(self.ticket.replied_at)
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ["student@test.com"])
        self.assertIn("Fixed in today's release & deployed.", mail.outbox[0].body)
        entry = StaffAuditLog.objects.get()
        self.assertEqual(entry.action, "ticket.update")
        self.assertEqual(entry.metadata["status"], ["open", "resolved"])
        self.assertTrue(entry.metadata["replied"])

        # The student sees the reply in their own list.
        student = APIClient()
        student.force_authenticate(self.student)
        mine = student.get("/api/support/tickets/").data["results"]
        self.assertEqual(next(t for t in mine if t["id"] == self.ticket.pk)["staff_reply"],
                         "Fixed in today's release & deployed.")

    def test_reply_creates_in_app_notification_without_a_second_email(self):
        from apps.notifications.models import Notification

        self.client.patch(f"/api/staff/tickets/{self.ticket.pk}/",
                          {"staff_reply": "Try clearing the cache."}, format="json")
        note = Notification.objects.get(user=self.student, kind="support")
        self.assertEqual(note.url, "#/support")
        self.assertIn(self.ticket.subject, note.title + note.body)
        self.assertEqual(len(mail.outbox), 1)  # the reply email only
        # A second reply is a new notification, not swallowed by de-duplication.
        self.client.patch(f"/api/staff/tickets/{self.ticket.pk}/",
                          {"staff_reply": "Also update the app."}, format="json")
        self.assertEqual(Notification.objects.filter(user=self.student, kind="support").count(), 2)

    def test_status_only_change_sends_no_email(self):
        response = self.client.patch(f"/api/staff/tickets/{self.ticket.pk}/", {"status": "in_progress"}, format="json")
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.data["email_sent"])
        self.assertEqual(len(mail.outbox), 0)
        self.assertEqual(StaffAuditLog.objects.get().metadata["status"], ["open", "in_progress"])

    def test_invalid_updates(self):
        url = f"/api/staff/tickets/{self.ticket.pk}/"
        self.assertEqual(self.client.patch(url, {"status": "deleted"}, format="json").status_code, 400)
        self.assertEqual(self.client.patch(url, {"staff_reply": "x" * 5001}, format="json").status_code, 400)
        self.assertEqual(self.client.patch(url, {}, format="json").status_code, 400)
        self.assertFalse(StaffAuditLog.objects.exists())


class StaffAuditListTests(StaffApiBase):
    def test_lists_entries_with_filters(self):
        self.client.post(f"/api/staff/users/{self.student.pk}/action/", {"action": "deactivate"}, format="json")
        rows = self.client.get("/api/staff/audit/").data["results"]
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["actor_repr"], "staffer")
        self.assertEqual(rows[0]["action"], "user.deactivate")
        self.assertEqual(rows[0]["target_repr"], "student")
        self.assertEqual(self.client.get("/api/staff/audit/?action=ticket.update").data["results"], [])
