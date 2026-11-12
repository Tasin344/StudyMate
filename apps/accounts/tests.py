"""Tests for the account forms, the password reset and the email verification.

The password reset is Django's own machinery with a form that accepts a
username as well as an email address, and a verification flow that runs on
signed tokens because the user model has no flag for it.
"""

from __future__ import annotations

import re
from io import StringIO

from django.contrib.auth import get_user_model
from django.core import mail
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase, override_settings
from django.urls import reverse

from apps.core.models import UsageEvent

from .forms import PasswordResetForm
from .services import (
    EMAIL_VERIFIED_EVENT,
    is_email_verified,
    issue_verification_token,
    verify_email_token,
)

User = get_user_model()

#: A password that passes every validator of the project.
NEW_PASSWORD = "AnotherStrongPass1!"


class PasswordResetFormTests(TestCase):
    """The reset form takes a username or an email address."""

    def setUp(self):
        self.user = User.objects.create_user(
            username="alice", email="alice@test.com", password="StrongPass123!"
        )

    def test_the_form_accepts_a_username(self):
        form = PasswordResetForm(data={"email": "alice"})
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(list(form.get_users("alice")), [self.user])

    def test_the_form_accepts_an_email_address(self):
        form = PasswordResetForm(data={"email": "alice@test.com"})
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(list(form.get_users("alice@test.com")), [self.user])

    def test_an_unknown_account_is_refused_without_saying_so(self):
        # The form has no error, because an error would tell a stranger
        # that the account is not there.
        form = PasswordResetForm(data={"email": "nobody"})
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.errors, {})
        self.assertEqual(list(form.get_users("nobody")), [])

    def test_a_known_and_an_unknown_account_read_the_same(self):
        known = PasswordResetForm(data={"email": "alice@test.com"})
        unknown = PasswordResetForm(data={"email": "nobody"})
        self.assertEqual(dict(known.errors), dict(unknown.errors))


class PasswordResetViewTests(TestCase):
    """The pages and the mail of the password reset."""

    def setUp(self):
        self.user = User.objects.create_user(
            username="alice", email="alice@test.com", password="StrongPass123!"
        )

    def test_the_reset_page_loads(self):
        response = self.client.get(reverse("accounts:password_reset"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Reset your password")

    def test_the_login_page_offers_the_reset(self):
        response = self.client.get(reverse("accounts:login"))
        self.assertContains(response, "Forgot your password?")
        self.assertContains(response, reverse("accounts:password_reset"))

    def test_the_mail_carries_an_absolute_link(self):
        response = self.client.post(
            reverse("accounts:password_reset"), {"email": "alice@test.com"}
        )
        self.assertRedirects(response, reverse("accounts:password_reset_done"))
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].subject, "Reset your StudyMate AI password")
        self.assertIn("http://testserver/accounts/reset/", mail.outbox[0].body)

    def test_an_unknown_account_gets_the_same_answer(self):
        known = self.client.post(
            reverse("accounts:password_reset"), {"email": "alice@test.com"}
        )
        unknown = self.client.post(
            reverse("accounts:password_reset"), {"email": "nobody"}
        )
        self.assertEqual(known.status_code, unknown.status_code)
        self.assertEqual(known["Location"], unknown["Location"])

    def test_an_unknown_account_gets_no_mail(self):
        self.client.post(reverse("accounts:password_reset"), {"email": "nobody"})
        self.assertEqual(len(mail.outbox), 0)

    def test_the_reset_link_sets_a_new_password(self):
        self.client.post(
            reverse("accounts:password_reset"), {"email": "alice@test.com"}
        )
        body = mail.outbox[0].body
        confirm_url = re.search(r"http://testserver(/accounts/reset/\S+)", body).group(1)

        # The link is only good once, so the token is moved into the
        # session and the page is served from a token-free URL.
        response = self.client.get(confirm_url)
        self.assertEqual(response.status_code, 302)
        form_url = response["Location"]

        response = self.client.get(form_url)
        self.assertContains(response, "Choose a new password")

        response = self.client.post(
            form_url,
            {"new_password1": NEW_PASSWORD, "new_password2": NEW_PASSWORD},
        )
        self.assertRedirects(response, reverse("accounts:password_reset_complete"))

        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(NEW_PASSWORD))

    def test_a_broken_reset_link_says_so(self):
        response = self.client.get("/accounts/reset/broken/broken/")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "This link is not valid")


class EmailVerificationTests(TestCase):
    """The signed token and the page that checks it."""

    def setUp(self):
        self.user = User.objects.create_user(
            username="alice", email="alice@test.com", password="StrongPass123!"
        )

    def test_the_token_round_trips(self):
        token = issue_verification_token(self.user)
        self.assertEqual(verify_email_token(token), self.user)

    def test_a_tampered_token_is_refused(self):
        token = issue_verification_token(self.user)
        # The signature covers the payload, so a single changed character
        # makes the token worthless.
        tampered = token[:4] + ("x" if token[4] != "x" else "y") + token[5:]
        self.assertIsNone(verify_email_token(tampered))

    def test_a_token_of_another_account_is_refused(self):
        other = User.objects.create_user(
            username="bob", email="bob@test.com", password="StrongPass123!"
        )
        token = issue_verification_token(self.user)
        self.assertNotEqual(verify_email_token(token), other)

    def test_the_link_verifies_the_address(self):
        token = issue_verification_token(self.user)
        response = self.client.get(
            reverse("accounts:verify_email", kwargs={"token": token})
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Your email is verified")
        self.assertTrue(is_email_verified(self.user))

    def test_a_broken_link_is_refused(self):
        response = self.client.get(
            reverse("accounts:verify_email", kwargs={"token": "not-a-token"})
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "This link is not valid")
        self.assertFalse(is_email_verified(self.user))

    def test_the_verification_is_recorded_once(self):
        token = issue_verification_token(self.user)
        url = reverse("accounts:verify_email", kwargs={"token": token})
        self.client.get(url)
        self.client.get(url)
        self.assertEqual(
            UsageEvent.objects.filter(
                user=self.user, event_type=EMAIL_VERIFIED_EVENT
            ).count(),
            1,
        )

    def test_the_registration_sends_a_verification_link(self):
        response = self.client.post(
            reverse("accounts:register"),
            {
                "username": "newstudent",
                "email": "new@test.com",
                "full_name": "New Student",
                "institution": "BUBT",
                "preferred_language": "en",
                "password1": NEW_PASSWORD,
                "password2": NEW_PASSWORD,
                "accept_terms": "on",
            },
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(len(mail.outbox), 1)
        # The link opens the app's verification route.
        self.assertIn("http://testserver/#/verify/", mail.outbox[0].body)


class AccountUrlTests(TestCase):
    """The new account routes reverse to the pages they should."""

    def test_the_password_reset_urls_reverse(self):
        self.assertEqual(
            reverse("accounts:password_reset"), "/accounts/password-reset/"
        )
        self.assertEqual(
            reverse("accounts:password_reset_done"), "/accounts/password-reset/done/"
        )
        self.assertEqual(
            reverse("accounts:password_reset_complete"),
            "/accounts/password-reset/complete/",
        )
        self.assertEqual(
            reverse(
                "accounts:password_reset_confirm",
                kwargs={"uidb64": "abc", "token": "def"},
            ),
            "/accounts/reset/abc/def/",
        )

    def test_the_verification_url_reverses(self):
        self.assertEqual(
            reverse("accounts:verify_email", kwargs={"token": "abc"}),
            "/accounts/verify-email/abc/",
        )


class DemoAccountTests(TestCase):
    """The published demo credentials must never become a production login."""

    def test_app_startup_creates_no_accounts(self):
        import sys
        from unittest import mock

        from django.apps import apps

        # Simulate a real server process: the old startup hook skipped itself
        # whenever "test" was on the command line, which would hide it here.
        with mock.patch.object(sys, "argv", ["manage.py", "runserver"]):
            apps.get_app_config("core").ready()
        self.assertFalse(get_user_model().objects.exists())

    @override_settings(DEBUG=False)
    def test_demo_command_refuses_with_debug_off(self):
        with self.assertRaises(CommandError):
            call_command("ensure_demo_user", stdout=StringIO())
        self.assertFalse(get_user_model().objects.filter(username="demo").exists())

    @override_settings(DEBUG=True)
    def test_demo_command_creates_a_plain_student_once(self):
        call_command("ensure_demo_user", stdout=StringIO())
        call_command("ensure_demo_user", stdout=StringIO())

        users = get_user_model().objects.filter(username="demo")
        self.assertEqual(users.count(), 1)
        demo = users.get()
        self.assertFalse(demo.is_superuser)
        self.assertFalse(demo.is_staff)
        self.assertTrue(demo.check_password("studymate123"))
