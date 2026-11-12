"""Tests for the support inbox API (the student side) and the profile flag."""

from __future__ import annotations

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase
from rest_framework.test import APIClient

from .models import SupportTicket

User = get_user_model()

URL = "/api/support/tickets/"


def ticket_payload(**overrides):
    data = {
        "category": "bug",
        "subject": "Quiz page does not load",
        "message": "When I open a quiz the page stays blank forever.",
        "page_url": "http://127.0.0.1:8000/#/quizzes",
    }
    data.update(overrides)
    return data


class SupportTicketApiTests(TestCase):
    def setUp(self):
        cache.clear()  # throttle buckets live in the cache
        self.user = User.objects.create_user(
            username="sam", email="sam@test.com", password="StrongPass123!"
        )
        self.other = User.objects.create_user(
            username="kim", email="kim@test.com", password="StrongPass123!"
        )
        self.client = APIClient()
        self.client.force_authenticate(self.user)

    def test_anonymous_cannot_create_or_list(self):
        anon = APIClient()
        self.assertIn(anon.post(URL, ticket_payload(), format="json").status_code, (401, 403))
        self.assertIn(anon.get(URL).status_code, (401, 403))
        self.assertFalse(SupportTicket.objects.exists())

    def test_create_ticket_records_user_and_context(self):
        response = self.client.post(
            URL, ticket_payload(), format="json", HTTP_USER_AGENT="TestBrowser/1.0"
        )
        self.assertEqual(response.status_code, 201, response.content)
        ticket = SupportTicket.objects.get()
        self.assertEqual(ticket.user, self.user)
        self.assertEqual(ticket.status, SupportTicket.Status.OPEN)
        self.assertEqual(ticket.user_agent, "TestBrowser/1.0")
        self.assertEqual(ticket.page_url, "http://127.0.0.1:8000/#/quizzes")
        self.assertEqual(response.data["status"], "open")
        self.assertEqual(response.data["category_label"], "Bug")

    def test_client_cannot_set_status_or_reply(self):
        response = self.client.post(
            URL,
            ticket_payload(status="resolved", staff_reply="Fixed!", user=str(self.other.pk)),
            format="json",
        )
        self.assertEqual(response.status_code, 201)
        ticket = SupportTicket.objects.get()
        self.assertEqual(ticket.status, SupportTicket.Status.OPEN)
        self.assertEqual(ticket.staff_reply, "")
        self.assertEqual(ticket.user, self.user)

    def test_validation(self):
        cases = [
            ticket_payload(subject="Hi"),
            ticket_payload(subject="x" * 151),
            ticket_payload(subject="Line one\nInjected: header"),
            ticket_payload(message="short"),
            ticket_payload(message="x" * 5001),
            ticket_payload(category="spam"),
            ticket_payload(page_url="x" * 501),
            ticket_payload(page_url="javascript:alert(1)"),
        ]
        for payload in cases:
            with self.subTest(payload=payload):
                response = self.client.post(URL, payload, format="json")
                self.assertEqual(response.status_code, 400, response.content)
        self.assertFalse(SupportTicket.objects.exists())

    def test_long_user_agent_is_truncated(self):
        response = self.client.post(URL, ticket_payload(), format="json", HTTP_USER_AGENT="A" * 999)
        self.assertEqual(response.status_code, 201)
        self.assertEqual(len(SupportTicket.objects.get().user_agent), 300)

    def test_list_returns_only_own_tickets_with_replies(self):
        mine = SupportTicket.objects.create(
            user=self.user, subject="Mine", message="My own message here",
            staff_reply="We fixed it.", status=SupportTicket.Status.RESOLVED,
        )
        SupportTicket.objects.create(user=self.other, subject="Theirs", message="Not yours to see")
        response = self.client.get(URL)
        self.assertEqual(response.status_code, 200)
        rows = response.data["results"]
        self.assertEqual([r["id"] for r in rows], [mine.pk])
        self.assertEqual(rows[0]["staff_reply"], "We fixed it.")
        self.assertEqual(rows[0]["status_label"], "Resolved")
        self.assertNotIn("user_agent", rows[0])

    def test_creation_is_throttled_per_day(self):
        for i in range(10):
            response = self.client.post(URL, ticket_payload(subject=f"Report number {i}"), format="json")
            self.assertEqual(response.status_code, 201, response.content)
        response = self.client.post(URL, ticket_payload(), format="json")
        self.assertEqual(response.status_code, 429)
        self.assertEqual(SupportTicket.objects.count(), 10)
        # Reading one's own tickets is not limited by the creation throttle.
        self.assertEqual(self.client.get(URL).status_code, 200)


class ProfileStaffFlagTests(TestCase):
    def test_profile_exposes_read_only_is_staff(self):
        user = User.objects.create_user(username="pat", email="pat@test.com", password="StrongPass123!")
        client = APIClient()
        client.force_authenticate(user)
        response = client.get("/api/auth/profile/")
        self.assertIs(response.data["is_staff"], False)

        response = client.patch("/api/auth/profile/", {"is_staff": True}, format="json")
        self.assertEqual(response.status_code, 200)
        user.refresh_from_db()
        self.assertFalse(user.is_staff)
        self.assertIs(response.data["is_staff"], False)

        user.is_staff = True
        user.save(update_fields=["is_staff"])
        self.assertIs(client.get("/api/auth/profile/").data["is_staff"], True)
