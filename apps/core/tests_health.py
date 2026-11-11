"""Tests for the health endpoint.

The health endpoint is what a deployment leans on, so it has to say
something true: a check that always answers "ok" is worse than no check
at all.
"""

from __future__ import annotations

from unittest import mock

from django.test import TestCase, override_settings
from django.urls import reverse


class HealthCheckTests(TestCase):
    """The plain probe."""

    def test_a_healthy_app_answers_ok(self):
        response = self.client.get(reverse("health"))
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["database"], "ok")
        self.assertEqual(payload["cache"], "ok")
        self.assertIn("vector_store", payload)
        self.assertIn("ai_provider", payload)
        self.assertIn("error_tracking", payload)
        self.assertIn("cache_backend", payload)

    def test_a_broken_database_is_reported(self):
        with mock.patch(
            "apps.core.views.connection.cursor", side_effect=RuntimeError("down")
        ):
            response = self.client.get(reverse("health"))
        self.assertEqual(response.status_code, 503)
        payload = response.json()
        self.assertEqual(payload["status"], "degraded")
        self.assertEqual(payload["database"], "error")

    def test_a_broken_cache_is_reported(self):
        with mock.patch(
            "apps.core.views._check_cache", return_value="error"
        ):
            response = self.client.get(reverse("health"))
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()["cache"], "error")

    def test_the_cache_backend_is_named(self):
        payload = self.client.get(reverse("health")).json()
        self.assertIn(payload["cache_backend"], {"redis", "local", "unknown"})

    def test_the_provider_is_named(self):
        payload = self.client.get(reverse("health")).json()
        self.assertIn(payload["ai_provider"], {"gemini", "fallback"})

    def test_the_provider_is_gemini_when_a_key_is_configured(self):
        with override_settings(GEMINI_API_KEY="a-key", AI_FALLBACK_ENABLED=False):
            payload = self.client.get(reverse("health")).json()
        self.assertEqual(payload["ai_provider"], "gemini")

    def test_the_provider_is_the_fallback_without_a_key(self):
        with override_settings(GEMINI_API_KEY="", AI_FALLBACK_ENABLED=True):
            payload = self.client.get(reverse("health")).json()
        self.assertEqual(payload["ai_provider"], "fallback")

    def test_error_tracking_is_reported_as_off_without_a_dsn(self):
        with override_settings(SENTRY_DSN=""):
            payload = self.client.get(reverse("health")).json()
        self.assertEqual(payload["error_tracking"], "off")

    def test_error_tracking_is_reported_as_on_with_a_dsn(self):
        with override_settings(SENTRY_DSN="https://key@example.invalid/1"):
            payload = self.client.get(reverse("health")).json()
        self.assertEqual(payload["error_tracking"], "on")

    def test_the_endpoint_only_answers_get(self):
        response = self.client.post(reverse("health"))
        self.assertEqual(response.status_code, 405)

    def test_an_empty_vector_store_is_not_a_failure(self):
        """A directory without an index yet is empty, not broken."""
        import tempfile

        with tempfile.TemporaryDirectory() as directory:
            with override_settings(CHROMA_DIR=directory):
                response = self.client.get(reverse("health"))
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()["vector_store"], "empty")


class DeepHealthCheckTests(TestCase):
    """The probe that opens the vector store."""

    def setUp(self):
        from apps.accounts.models import User

        self.admin = User.objects.create_user(
            username="health-admin",
            email="health-admin@test.com",
            password="StrongPass123!",
            role=User.Role.ADMIN,
            is_staff=True,
        )
        self.client.force_login(self.admin)

    def test_the_deep_check_counts_the_vectors(self):
        response = self.client.get(reverse("health"), {"deep": "1"})
        self.assertEqual(response.status_code, 200, response.content)
        payload = response.json()
        self.assertEqual(payload["vector_store"], "ok")
        self.assertIn("vectors", payload)
        self.assertIsInstance(payload["vectors"], int)

    def test_a_missing_vector_store_is_not_a_failure(self):
        """A fresh installation has no index yet, and that is not broken."""
        import shutil
        import tempfile

        directory = tempfile.mkdtemp()
        shutil.rmtree(directory, ignore_errors=True)

        with override_settings(CHROMA_DIR=directory):
            response = self.client.get(reverse("health"))
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()["vector_store"], "missing")

    def test_a_broken_vector_store_is_reported(self):
        with mock.patch(
            "apps.core.views._count_vectors", side_effect=RuntimeError("down")
        ):
            response = self.client.get(reverse("health"), {"deep": "1"})
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()["vector_store"], "error")
