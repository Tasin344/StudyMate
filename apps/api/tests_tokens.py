"""Tests for the API token layer.

The token is a bearer credential, so these tests are mostly about the two
things that matter: the key is never stored in the clear, and a token
that should not work does not work.
"""

from __future__ import annotations

from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from apps.api.models import ApiToken, hash_token

User = get_user_model()


class ApiTokenModelTests(TestCase):
    """The token model on its own."""

    def setUp(self):
        self.user = User.objects.create_user(
            username="token-user", email="token-user@test.com", password="StrongPass123!"
        )

    def test_the_key_is_never_stored_in_the_clear(self):
        token, key = ApiToken.issue(self.user)

        self.assertTrue(key)
        self.assertNotEqual(token.key_hash, key)
        self.assertEqual(token.key_hash, hash_token(key))
        # The raw key is nowhere in the row.
        for value in token.__dict__.values():
            self.assertNotEqual(value, key)

    def test_two_tokens_are_never_the_same(self):
        _, first = ApiToken.issue(self.user)
        _, second = ApiToken.issue(self.user)
        self.assertNotEqual(first, second)

    def test_the_prefix_is_the_start_of_the_key(self):
        token, key = ApiToken.issue(self.user)
        self.assertTrue(key.startswith(token.prefix))
        self.assertLessEqual(len(token.prefix), 16)

    def test_a_valid_key_resolves_to_its_token(self):
        token, key = ApiToken.issue(self.user)
        resolved = ApiToken.resolve(key)
        self.assertIsNotNone(resolved)
        self.assertEqual(resolved.pk, token.pk)

    def test_an_unknown_key_resolves_to_nothing(self):
        self.assertIsNone(ApiToken.resolve("not-a-key"))
        self.assertIsNone(ApiToken.resolve(""))

    def test_a_revoked_token_resolves_to_nothing(self):
        token, key = ApiToken.issue(self.user)
        ApiToken.objects.filter(pk=token.pk).update(revoked_at=timezone.now())
        self.assertIsNone(ApiToken.resolve(key))

    def test_an_expired_token_resolves_to_nothing(self):
        token, key = ApiToken.issue(self.user)
        ApiToken.objects.filter(pk=token.pk).update(
            expires_at=timezone.now() - timedelta(seconds=1)
        )
        self.assertIsNone(ApiToken.resolve(key))

    def test_a_token_has_an_expiry_date(self):
        with override_settings(API_TOKEN_TTL_DAYS=7):
            token, _ = ApiToken.issue(self.user)
        self.assertIsNotNone(token.expires_at)
        self.assertAlmostEqual(
            (token.expires_at - token.created_at).total_seconds(),
            7 * 24 * 60 * 60,
            delta=5,
        )

    def test_a_token_without_a_lifetime_never_expires(self):
        with override_settings(API_TOKEN_TTL_DAYS=0):
            token, _ = ApiToken.issue(self.user)
        self.assertIsNone(token.expires_at)
        self.assertTrue(token.is_active)

    def test_the_oldest_session_is_revoked_when_the_limit_is_passed(self):
        with override_settings(API_MAX_ACTIVE_TOKENS=2):
            first, _ = ApiToken.issue(self.user)
            second, _ = ApiToken.issue(self.user)
            third, _ = ApiToken.issue(self.user)

        first.refresh_from_db()
        second.refresh_from_db()
        third.refresh_from_db()
        self.assertTrue(first.is_revoked)
        self.assertFalse(second.is_revoked)
        self.assertFalse(third.is_revoked)

    def test_an_expired_session_does_not_count_towards_the_limit(self):
        with override_settings(API_MAX_ACTIVE_TOKENS=1):
            stale, _ = ApiToken.issue(self.user)
            ApiToken.objects.filter(pk=stale.pk).update(
                expires_at=timezone.now() - timedelta(seconds=1)
            )
            fresh, _ = ApiToken.issue(self.user)

        stale.refresh_from_db()
        fresh.refresh_from_db()
        self.assertFalse(stale.is_revoked, "an expired token was revoked for no reason")
        self.assertFalse(fresh.is_revoked)

    def test_revoke_all_ends_every_session(self):
        ApiToken.issue(self.user)
        ApiToken.issue(self.user)
        revoked = ApiToken.revoke_all(self.user)
        self.assertEqual(revoked, 2)
        self.assertEqual(
            ApiToken.objects.filter(user=self.user, revoked_at__isnull=True).count(), 0
        )

    def test_the_issue_records_where_the_call_came_from(self):
        token, _ = ApiToken.issue(
            self.user, user_agent="TestBrowser/1.0", ip_address="10.0.0.9"
        )
        self.assertEqual(token.user_agent, "TestBrowser/1.0")
        self.assertEqual(token.ip_address, "10.0.0.9")


class TokenAuthenticationTests(TestCase):
    """The authentication class, through the API."""

    def setUp(self):
        self.client = APIClient()
        self.user = User.objects.create_user(
            username="auth-user", email="auth-user@test.com", password="StrongPass123!"
        )

    def test_a_valid_token_is_accepted(self):
        _, key = ApiToken.issue(self.user)
        response = self.client.get(
            "/api/v1/auth/profile/", HTTP_AUTHORIZATION=f"Token {key}"
        )
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["username"], "auth-user")

    def test_an_unknown_key_is_refused(self):
        response = self.client.get(
            "/api/v1/auth/profile/", HTTP_AUTHORIZATION="Token nonsense"
        )
        self.assertEqual(response.status_code, 401)

    def test_a_revoked_token_is_refused(self):
        token, key = ApiToken.issue(self.user)
        ApiToken.objects.filter(pk=token.pk).update(revoked_at=timezone.now())
        response = self.client.get(
            "/api/v1/auth/profile/", HTTP_AUTHORIZATION=f"Token {key}"
        )
        self.assertEqual(response.status_code, 401)

    def test_an_expired_token_is_refused(self):
        token, key = ApiToken.issue(self.user)
        ApiToken.objects.filter(pk=token.pk).update(
            expires_at=timezone.now() - timedelta(seconds=1)
        )
        response = self.client.get(
            "/api/v1/auth/profile/", HTTP_AUTHORIZATION=f"Token {key}"
        )
        self.assertEqual(response.status_code, 401)

    def test_a_token_without_the_keyword_is_not_ours(self):
        """A header the class does not own is left to another authenticator."""
        response = self.client.get(
            "/api/v1/auth/profile/", HTTP_AUTHORIZATION="Bearer something"
        )
        self.assertEqual(response.status_code, 401)

    def test_a_malformed_header_is_refused(self):
        response = self.client.get(
            "/api/v1/auth/profile/", HTTP_AUTHORIZATION="Token"
        )
        self.assertEqual(response.status_code, 401)

    def test_the_last_used_stamp_is_written(self):
        token, key = ApiToken.issue(self.user)
        self.assertIsNone(token.last_used_at)
        self.client.get("/api/v1/auth/profile/", HTTP_AUTHORIZATION=f"Token {key}")
        token.refresh_from_db()
        self.assertIsNotNone(token.last_used_at)


class AuthEndpointTests(TestCase):
    """The endpoints that hand out and take back tokens."""

    def setUp(self):
        self.client = APIClient()

    def register(self, username="new-user"):
        return self.client.post(
            "/api/v1/auth/register/",
            {
                "username": username,
                "email": f"{username}@test.com",
                "password": "StrongPass123!",
                "password_confirm": "StrongPass123!",
                "accept_terms": True,
            },
            format="json",
        )

    def test_registration_returns_a_usable_token(self):
        response = self.register()
        self.assertEqual(response.status_code, 201, response.data)
        self.assertIn("token", response.data)
        self.assertIn("token_prefix", response.data)

        profile = self.client.get(
            "/api/v1/auth/profile/",
            HTTP_AUTHORIZATION=f"Token {response.data['token']}",
        )
        self.assertEqual(profile.status_code, 200, profile.data)

    def test_signing_in_returns_a_new_token(self):
        self.register()
        response = self.client.post(
            "/api/v1/auth/login/",
            {"username": "new-user", "password": "StrongPass123!"},
            format="json",
        )
        self.assertEqual(response.status_code, 200, response.data)
        self.assertIn("token", response.data)

    def test_signing_in_twice_leaves_two_live_sessions(self):
        self.register()
        self.client.post(
            "/api/v1/auth/login/",
            {"username": "new-user", "password": "StrongPass123!"},
            format="json",
        )
        tokens = self.client.get("/api/v1/auth/tokens/").data["tokens"]
        self.assertEqual(len(tokens), 2)

    def test_signing_out_ends_only_the_session_that_was_used(self):
        self.register()
        first = self.client.post(
            "/api/v1/auth/login/",
            {"username": "new-user", "password": "StrongPass123!"},
            format="json",
        ).data["token"]
        second = self.client.post(
            "/api/v1/auth/login/",
            {"username": "new-user", "password": "StrongPass123!"},
            format="json",
        ).data["token"]

        response = self.client.post(
            "/api/v1/auth/logout/", HTTP_AUTHORIZATION=f"Token {first}"
        )
        self.assertEqual(response.status_code, 204)

        refused = self.client.get(
            "/api/v1/auth/profile/", HTTP_AUTHORIZATION=f"Token {first}"
        )
        self.assertEqual(refused.status_code, 401)

        still_good = self.client.get(
            "/api/v1/auth/profile/", HTTP_AUTHORIZATION=f"Token {second}"
        )
        self.assertEqual(still_good.status_code, 200)

    def test_changing_the_password_ends_every_session(self):
        key = self.register().data["token"]
        token = ApiToken.objects.get(key_hash=hash_token(key))

        response = self.client.post(
            "/api/v1/auth/change-password/",
            {
                "current_password": "StrongPass123!",
                "new_password": "EvenStronger123!",
                "new_password_confirm": "EvenStronger123!",
            },
            format="json",
            HTTP_AUTHORIZATION=f"Token {key}",
        )
        self.assertEqual(response.status_code, 200, response.data)

        token.refresh_from_db()
        self.assertTrue(token.is_revoked)

    def test_the_session_list_shows_the_prefix_but_never_the_key(self):
        key = self.register().data["token"]
        listing = self.client.get(
            "/api/v1/auth/tokens/", HTTP_AUTHORIZATION=f"Token {key}"
        ).data
        self.assertEqual(len(listing["tokens"]), 1)
        entry = listing["tokens"][0]
        self.assertTrue(entry["prefix"])
        self.assertTrue(entry["current"])
        self.assertNotIn("key_hash", entry)
        self.assertNotIn("key", entry)

    def test_every_session_can_be_revoked_at_once(self):
        key = self.register().data["token"]
        self.client.post(
            "/api/v1/auth/login/",
            {"username": "new-user", "password": "StrongPass123!"},
            format="json",
        )
        response = self.client.post(
            "/api/v1/auth/tokens/revoke/", HTTP_AUTHORIZATION=f"Token {key}"
        )
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["revoked"], 2)
        self.assertEqual(
            ApiToken.objects.filter(revoked_at__isnull=True).count(), 0
        )

    def test_the_api_is_reachable_under_both_paths(self):
        key = self.register().data["token"]
        for prefix in ("/api", "/api/v1"):
            response = self.client.get(
                f"{prefix}/auth/tokens/", HTTP_AUTHORIZATION=f"Token {key}"
            )
            self.assertEqual(response.status_code, 200, response.data)
