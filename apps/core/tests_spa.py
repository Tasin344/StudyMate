"""Tests for the single-page app shell served at ``/``."""

from __future__ import annotations

from django.conf import settings
from django.contrib.auth import get_user_model
from django.test import Client, TestCase


class SpaShellTests(TestCase):
    """The SPA must always be able to make CSRF-protected writes."""

    def test_spa_root_sets_csrf_cookie_for_anonymous_visitor(self):
        response = Client(enforce_csrf_checks=True).get("/")
        self.assertEqual(response.status_code, 200)
        self.assertIn(settings.CSRF_COOKIE_NAME, response.cookies)

    def test_spa_sets_csrf_cookie_when_only_a_session_survives(self):
        # A logged-in user whose csrftoken cookie was cleared or expired
        # (the session cookie outlived it) must get a fresh one from the
        # shell; otherwise every POST/PATCH/DELETE from the SPA fails 403.
        user = get_user_model().objects.create_user(username="spa-user", password="x-Strong-pass-123")
        client = Client(enforce_csrf_checks=True)
        client.force_login(user)
        client.cookies.pop(settings.CSRF_COOKIE_NAME, None)

        response = client.get("/")

        self.assertIn(settings.CSRF_COOKIE_NAME, response.cookies)
        token = response.cookies[settings.CSRF_COOKIE_NAME].value
        write = client.post(
            "/api/courses/",
            {"code": "SPA 101", "title": "Shell"},
            content_type="application/json",
            HTTP_X_CSRFTOKEN=token,
        )
        self.assertEqual(write.status_code, 201, write.content[:300])

    def test_spa_inline_scripts_carry_the_csp_nonce(self):
        response = self.client.get("/")
        html = response.content.decode()
        self.assertNotIn("<script>", html, "every inline <script> needs the CSP nonce")

    def test_spa_serves_the_vite_build(self):
        html = self.client.get("/").content.decode()
        self.assertIn('type="module"', html)
        self.assertIn("/static/spa/dist/assets/", html)
        self.assertNotIn("babel", html.lower(), "the runtime JSX compiler must be gone")

    def test_spa_csp_is_strict(self):
        policy = self.client.get("/")["Content-Security-Policy"]
        script_src = next(p for p in policy.split(";") if p.strip().startswith("script-src"))
        self.assertNotIn("unsafe-eval", script_src)
        self.assertNotIn("unsafe-inline", script_src)
        self.assertNotIn("https:", policy.replace("https://", "https:"), policy)
        self.assertIn("frame-ancestors 'none'", policy)
