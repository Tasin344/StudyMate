"""API tests: registration terms, password reset, email verification,
signing out everywhere."""

from __future__ import annotations

import re
from datetime import timedelta
from unittest import mock

from django.contrib.auth import get_user_model
from django.contrib.auth.tokens import default_token_generator
from django.core import mail
from django.core.cache import cache
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode
from rest_framework.test import APIClient

from apps.api.models import ApiToken
from apps.core.models import UsageEvent

from .services import EMAIL_VERIFIED_EVENT, is_email_verified, issue_verification_token

User = get_user_model()

PASSWORD = "StrongPass123!"
NEW_PASSWORD = "AnotherStrongPass1!"


class ThrottleIsolationMixin:
    """Every test starts with empty rate-limit buckets."""

    def setUp(self):
        super().setUp()
        cache.clear()
        self.addCleanup(cache.clear)


def _reset_parts(user):
    return urlsafe_base64_encode(force_bytes(user.pk)), default_token_generator.make_token(user)


class RegistrationTermsTests(ThrottleIsolationMixin, TestCase):
    def payload(self, **extra):
        return {
            "username": "newbie",
            "email": "newbie@test.com",
            "password": NEW_PASSWORD,
            "password_confirm": NEW_PASSWORD,
            **extra,
        }

    def test_registration_without_accepting_the_terms_is_refused(self):
        response = APIClient().post(reverse("api:register"), self.payload(), format="json")
        self.assertEqual(response.status_code, 400)
        self.assertIn("accept_terms", response.data)
        self.assertFalse(User.objects.filter(username="newbie").exists())

    def test_the_error_message_names_the_problem(self):
        response = APIClient().post(
            reverse("api:register"), self.payload(password="123", password_confirm="123",
                                                   accept_terms=True), format="json"
        )
        self.assertEqual(response.status_code, 400)
        self.assertTrue(response.data["error"]["message"].startswith("Password: "))
        self.assertIn("password", response.data)

    def test_terms_set_to_false_is_refused(self):
        response = APIClient().post(
            reverse("api:register"), self.payload(accept_terms=False), format="json"
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("accept_terms", response.data)

    def test_every_problem_is_reported_at_once(self):
        response = APIClient().post(
            reverse("api:register"),
            self.payload(password_confirm="Different123!"),
            format="json",
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("accept_terms", response.data)
        self.assertIn("password_confirm", response.data)

    def test_accepting_the_terms_records_when(self):
        before = timezone.now()
        response = APIClient().post(
            reverse("api:register"), self.payload(accept_terms=True), format="json"
        )
        self.assertEqual(response.status_code, 201, response.data)
        user = User.objects.get(username="newbie")
        self.assertIsNotNone(user.terms_accepted_at)
        self.assertGreaterEqual(user.terms_accepted_at, before)
        self.assertIsNotNone(response.data["user"]["terms_accepted_at"])
        self.assertFalse(response.data["user"]["email_verified"])

    def test_the_verification_mail_links_to_the_app(self):
        APIClient().post(reverse("api:register"), self.payload(accept_terms=True), format="json")
        self.assertEqual(len(mail.outbox), 1)
        self.assertRegex(mail.outbox[0].body, r"http://testserver/#/verify/\S+")

    def test_the_web_form_requires_the_terms_too(self):
        data = {
            "username": "formuser",
            "email": "form@test.com",
            "password1": NEW_PASSWORD,
            "password2": NEW_PASSWORD,
            "preferred_language": "en",
        }
        response = Client().post(reverse("accounts:register"), data)
        self.assertEqual(response.status_code, 200)
        self.assertFalse(User.objects.filter(username="formuser").exists())

        response = Client().post(reverse("accounts:register"), {**data, "accept_terms": "on"})
        self.assertEqual(response.status_code, 302)
        self.assertIsNotNone(User.objects.get(username="formuser").terms_accepted_at)

    def test_existing_users_without_a_recorded_acceptance_can_still_sign_in(self):
        User.objects.create_user(username="old", email="old@test.com", password=PASSWORD)
        response = APIClient().post(
            reverse("api:login"), {"username": "old", "password": PASSWORD}, format="json"
        )
        self.assertEqual(response.status_code, 200, response.data)
        self.assertIsNone(response.data["user"]["terms_accepted_at"])


class ProfilePayloadTests(ThrottleIsolationMixin, TestCase):
    def test_the_profile_carries_the_lifecycle_state(self):
        user = User.objects.create_user(username="p", email="p@test.com", password=PASSWORD)
        client = APIClient()
        client.force_authenticate(user)
        data = client.get(reverse("api:profile")).data
        self.assertEqual(data["email_verified"], False)
        self.assertIn("terms_accepted_at", data)
        self.assertIsNone(data["onboarding_dismissed_at"])

        UsageEvent.objects.create(user=user, event_type=EMAIL_VERIFIED_EVENT)
        self.assertTrue(client.get(reverse("api:profile")).data["email_verified"])


class PasswordResetRequestTests(ThrottleIsolationMixin, TestCase):
    url = "/api/auth/password-reset/"

    def setUp(self):
        super().setUp()
        self.user = User.objects.create_user(
            username="alice", email="alice@test.com", password=PASSWORD
        )
        self.client = APIClient()

    def post(self, value, ip="10.0.0.1"):
        return self.client.post(self.url, {"email": value}, format="json", REMOTE_ADDR=ip)

    def test_the_answer_is_the_same_whether_or_not_the_account_exists(self):
        known = self.post("alice@test.com")
        unknown = self.post("nobody@test.com", ip="10.0.0.2")
        self.assertEqual(known.status_code, 200)
        self.assertEqual(unknown.status_code, 200)
        self.assertEqual(known.data, unknown.data)
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ["alice@test.com"])

    def test_a_username_works_as_well(self):
        self.post("alice")
        self.assertEqual(len(mail.outbox), 1)

    def test_the_mail_links_to_the_app_route(self):
        self.post("alice@test.com")
        match = re.search(r"http://testserver/#/reset/([^/\s]+)/([^/\s]+)", mail.outbox[0].body)
        self.assertIsNotNone(match, mail.outbox[0].body)
        uid, token = match.groups()
        self.assertTrue(default_token_generator.check_token(self.user, token))
        self.assertEqual(uid, urlsafe_base64_encode(force_bytes(self.user.pk)))

    @override_settings(SITE_URL="https://study.example.org")
    def test_the_link_uses_site_url_when_configured(self):
        self.post("alice@test.com")
        self.assertIn("https://study.example.org/#/reset/", mail.outbox[0].body)

    def test_inactive_accounts_get_no_mail(self):
        self.user.is_active = False
        self.user.save()
        response = self.post("alice@test.com")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(mail.outbox), 0)

    def test_an_empty_value_is_a_validation_error(self):
        response = self.client.post(self.url, {"email": ""}, format="json")
        self.assertEqual(response.status_code, 400)

    def test_requests_are_limited_per_account_name_across_addresses(self):
        for i in range(5):
            self.assertEqual(self.post("alice@test.com", ip=f"10.0.1.{i}").status_code, 200)
        self.assertEqual(self.post("ALICE@test.com ", ip="10.0.1.99").status_code, 429)

    def test_unknown_names_are_limited_exactly_like_known_ones(self):
        for i in range(5):
            self.assertEqual(self.post("ghost@test.com", ip=f"10.0.2.{i}").status_code, 200)
        self.assertEqual(self.post("ghost@test.com", ip="10.0.2.99").status_code, 429)

    def test_requests_are_limited_per_address_across_account_names(self):
        for i in range(20):
            self.assertEqual(self.post(f"user{i}@test.com", ip="10.0.3.1").status_code, 200)
        self.assertEqual(self.post("another@test.com", ip="10.0.3.1").status_code, 429)
        self.assertEqual(self.post("another@test.com", ip="10.0.3.2").status_code, 200)


class PasswordResetConfirmTests(ThrottleIsolationMixin, TestCase):
    url = "/api/auth/password-reset/confirm/"

    def setUp(self):
        super().setUp()
        self.user = User.objects.create_user(
            username="bob", email="bob@test.com", password=PASSWORD
        )
        self.client = APIClient()

    def confirm(self, uid=None, token=None, password=NEW_PASSWORD, confirm=None):
        default_uid, default_token = _reset_parts(self.user)
        return self.client.post(
            self.url,
            {
                "uid": uid or default_uid,
                "token": token or default_token,
                "new_password": password,
                "new_password_confirm": confirm if confirm is not None else password,
            },
            format="json",
        )

    def test_a_valid_link_sets_the_new_password(self):
        response = self.confirm()
        self.assertEqual(response.status_code, 200, response.data)
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(NEW_PASSWORD))

    def test_the_reset_revokes_tokens_and_ends_other_sessions(self):
        _token, key = ApiToken.issue(self.user)
        browser = Client()
        browser.force_login(self.user)
        self.assertEqual(browser.get("/api/auth/profile/").status_code, 200)

        self.assertEqual(self.confirm().status_code, 200)

        self.assertFalse(ApiToken.objects.filter(user=self.user, revoked_at__isnull=True).exists())
        token_client = APIClient()
        token_client.credentials(HTTP_AUTHORIZATION=f"Token {key}")
        self.assertEqual(token_client.get("/api/auth/profile/").status_code, 401)
        self.assertIn(browser.get("/api/auth/profile/").status_code, (401, 403))

    def test_the_reset_unlocks_and_verifies_the_account(self):
        self.user.failed_login_attempts = 5
        self.user.locked_until = timezone.now() + timedelta(minutes=10)
        self.user.save()
        self.confirm()
        self.user.refresh_from_db()
        self.assertEqual(self.user.failed_login_attempts, 0)
        self.assertIsNone(self.user.locked_until)
        self.assertTrue(is_email_verified(self.user))

    def test_a_link_works_only_once(self):
        uid, token = _reset_parts(self.user)
        self.assertEqual(self.confirm(uid, token).status_code, 200)
        response = self.confirm(uid, token, password="YetAnotherPass9!")
        self.assertEqual(response.status_code, 400)
        self.assertIn("token", response.data)

    def test_an_expired_link_is_refused(self):
        uid, token = _reset_parts(self.user)
        later = default_token_generator._now() + timedelta(days=4)
        with mock.patch.object(type(default_token_generator), "_now", return_value=later):
            response = self.confirm(uid, token)
        self.assertEqual(response.status_code, 400)
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(PASSWORD))

    def test_a_tampered_token_or_uid_is_refused(self):
        self.assertEqual(self.confirm(token="abc-123").status_code, 400)
        self.assertEqual(self.confirm(uid="bm9ib2R5").status_code, 400)
        self.assertEqual(self.confirm(uid="!!!").status_code, 400)

    def test_the_password_validators_apply(self):
        response = self.confirm(password="123")
        self.assertEqual(response.status_code, 400)
        self.assertIn("new_password", response.data)
        self.assertTrue(response.data["new_password"])
        response = self.confirm(password="bob")
        self.assertEqual(response.status_code, 400)

    def test_the_two_passwords_must_match(self):
        response = self.confirm(confirm="Different123!x")
        self.assertEqual(response.status_code, 400)
        self.assertIn("new_password_confirm", response.data)

    def test_the_link_can_be_checked_before_typing_a_password(self):
        uid, token = _reset_parts(self.user)
        url = "/api/auth/password-reset/validate/"
        ok = self.client.post(url, {"uid": uid, "token": token}, format="json")
        self.assertEqual(ok.status_code, 200)
        self.assertEqual(ok.data["username"], "bob")
        bad = self.client.post(url, {"uid": uid, "token": "nope-nope"}, format="json")
        self.assertEqual(bad.status_code, 400)


class EmailVerificationApiTests(ThrottleIsolationMixin, TestCase):
    def setUp(self):
        super().setUp()
        self.user = User.objects.create_user(
            username="carol", email="carol@test.com", password=PASSWORD
        )
        self.client = APIClient()

    def test_a_valid_token_verifies_the_address_once(self):
        token = issue_verification_token(self.user)
        first = self.client.post("/api/auth/verify-email/", {"token": token}, format="json")
        self.assertEqual(first.status_code, 200)
        self.assertEqual(first.data, {"verified": True, "already_verified": False})
        second = self.client.post("/api/auth/verify-email/", {"token": token}, format="json")
        self.assertEqual(second.data["already_verified"], True)
        self.assertEqual(
            UsageEvent.objects.filter(user=self.user, event_type=EMAIL_VERIFIED_EVENT).count(), 1
        )

    def test_a_tampered_token_is_refused(self):
        token = issue_verification_token(self.user) + "x"
        response = self.client.post("/api/auth/verify-email/", {"token": token}, format="json")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.data["error"]["code"], "invalid_token")
        self.assertFalse(is_email_verified(self.user))

    def test_an_expired_token_is_refused(self):
        token = issue_verification_token(self.user)
        import time as real_time

        later = real_time.time() + 4 * 24 * 3600
        with mock.patch("django.core.signing.time.time", return_value=later):
            response = self.client.post("/api/auth/verify-email/", {"token": token}, format="json")
        self.assertEqual(response.status_code, 400)

    def test_resending_needs_a_signed_in_user(self):
        response = self.client.post("/api/auth/verify-email/resend/")
        self.assertEqual(response.status_code, 401)

    def test_resending_sends_a_fresh_link(self):
        self.client.force_authenticate(self.user)
        response = self.client.post("/api/auth/verify-email/resend/")
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.data["sent"])
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn("/#/verify/", mail.outbox[0].body)

    def test_a_verified_address_gets_no_mail(self):
        UsageEvent.objects.create(user=self.user, event_type=EMAIL_VERIFIED_EVENT)
        self.client.force_authenticate(self.user)
        response = self.client.post("/api/auth/verify-email/resend/")
        self.assertEqual(response.data, {"sent": False, "already_verified": True})
        self.assertEqual(len(mail.outbox), 0)

    def test_resending_is_rate_limited(self):
        self.client.force_authenticate(self.user)
        for _ in range(3):
            self.assertEqual(self.client.post("/api/auth/verify-email/resend/").status_code, 200)
        self.assertEqual(self.client.post("/api/auth/verify-email/resend/").status_code, 429)
        self.assertEqual(len(mail.outbox), 3)


class SignOutEverywhereTests(ThrottleIsolationMixin, TestCase):
    def setUp(self):
        super().setUp()
        self.user = User.objects.create_user(
            username="dave", email="dave@test.com", password=PASSWORD
        )

    def test_it_needs_a_signed_in_user(self):
        self.assertEqual(APIClient().post("/api/account/sign-out-all/").status_code, 401)

    def test_other_devices_are_signed_out_and_this_one_stays(self):
        _t1, key = ApiToken.issue(self.user)
        other = Client()
        other.force_login(self.user)
        this = Client()
        this.force_login(self.user)
        old_key = this.session.session_key

        response = this.post("/api/account/sign-out-all/")
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()["revoked"], 1)

        self.assertIn(other.get("/api/auth/profile/").status_code, (401, 403))
        self.assertEqual(this.get("/api/auth/profile/").status_code, 200)
        self.assertNotEqual(this.session.session_key, old_key)
        token_client = APIClient()
        token_client.credentials(HTTP_AUTHORIZATION=f"Token {key}")
        self.assertEqual(token_client.get("/api/auth/profile/").status_code, 401)

    def test_epoch_zero_keeps_djangos_own_session_hash(self):
        # Sessions created before the epoch existed must stay valid.
        from django.contrib.auth.base_user import AbstractBaseUser

        self.assertEqual(
            self.user.get_session_auth_hash(),
            AbstractBaseUser._get_session_auth_hash(self.user),
        )
        self.user.session_epoch = 1
        self.assertNotEqual(
            self.user.get_session_auth_hash(),
            AbstractBaseUser._get_session_auth_hash(self.user),
        )
