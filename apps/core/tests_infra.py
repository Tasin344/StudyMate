"""Tests for the infrastructure area: API docs, client config, Sentry, logs, env docs."""

from __future__ import annotations

import copy
import io
import json
import logging
import os
import re
import tempfile
from pathlib import Path
from unittest import mock

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import SimpleTestCase, TestCase, override_settings

from studymate.logging import JsonFormatter, RequestIdFilter
from studymate.release import git_sha, release_name
from studymate.settings_parts.infra import sentry_ingest_origin

User = get_user_model()

DOC_URLS = ("/api/schema/", "/api/docs/", "/api/redoc/", "/api/v1/docs/")

#: The docs pages use ``{% static %}``; with DEBUG off the manifest storage
#: would need a fresh ``collectstatic`` (CI runs one; these tests do not rely on it).
PLAIN_STATIC = {
    **settings.STORAGES,
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
}


@override_settings(STORAGES=PLAIN_STATIC)
class ApiDocsTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.student = User.objects.create_user("docs_student", "s@example.com", "x-Strong-pass-123")
        cls.staff = User.objects.create_user(
            "docs_staff", "t@example.com", "x-Strong-pass-123", is_staff=True
        )

    @override_settings(DEBUG=True)
    def test_docs_are_open_while_debug_is_on(self):
        for url in DOC_URLS:
            self.assertEqual(self.client.get(url).status_code, 200, url)

    @override_settings(DEBUG=False)
    def test_docs_are_staff_only_when_debug_is_off(self):
        for url in DOC_URLS:
            self.assertIn(self.client.get(url).status_code, (401, 403), url)
        self.client.force_login(self.student)
        for url in DOC_URLS:
            self.assertEqual(self.client.get(url).status_code, 403, url)
        self.client.force_login(self.staff)
        for url in DOC_URLS:
            self.assertEqual(self.client.get(url).status_code, 200, url)

    @override_settings(DEBUG=False)
    def test_docs_pages_use_local_assets_and_no_unnonced_inline_script(self):
        self.client.force_login(self.staff)
        for url in ("/api/docs/", "/api/redoc/"):
            response = self.client.get(url)
            html = response.content.decode()
            self.assertIn("/static/drf_spectacular_sidecar/", html, url)
            self.assertNotIn("cdn.jsdelivr.net", html, url)
            self.assertNotIn("fonts.googleapis.com", html, url)
            self.assertEqual(re.findall(r"<script(?![^>]*\bsrc=)(?![^>]*\bnonce=)", html), [], url)
            self.assertIn("default-src 'self'", response["Content-Security-Policy"])
        # The Swagger initialiser is served as a script from the same origin.
        script = self.client.get("/api/docs/?script=")
        self.assertEqual(script.status_code, 200)
        self.assertIn("SwaggerUIBundle", script.content.decode())

    @override_settings(DEBUG=True)
    def test_schema_documents_the_versioned_api_once(self):
        response = self.client.get("/api/schema/", HTTP_ACCEPT="application/vnd.oai.openapi+json")
        schema = json.loads(response.content)
        self.assertEqual(schema["info"]["title"], "StudyMate AI API")
        paths = list(schema["paths"])
        self.assertTrue(paths)
        self.assertTrue(all(p.startswith("/api/v1/") for p in paths), paths[:5])
        self.assertIn("/api/v1/courses/", paths)
        self.assertNotIn("/api/v1/schema/", paths)
        schemes = schema["components"]["securitySchemes"]
        self.assertEqual(schemes["tokenAuth"]["name"], "Authorization")
        self.assertIn("cookieAuth", schemes)
        # The placeholder user lets the generator type the UUID path ids.
        course_id = schema["paths"]["/api/v1/courses/{id}/"]["get"]["parameters"][0]
        self.assertEqual(course_id["schema"].get("format"), "uuid")

    def test_schema_command_generates_without_errors(self):
        with tempfile.TemporaryDirectory() as tmp:
            out, err = io.StringIO(), io.StringIO()
            call_command("spectacular", file=f"{tmp}/schema.yml", validate=True, stdout=out, stderr=err)
            self.assertTrue(Path(tmp, "schema.yml").stat().st_size > 10_000)
        self.assertNotRegex(err.getvalue(), r"Errors:\s+[1-9]")


class ClientConfigTests(TestCase):
    def test_config_is_public_and_cacheable(self):
        response = self.client.get("/api/config/")
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(set(body), {"environment", "release", "sentry_dsn"})
        self.assertEqual(body["release"], settings.SENTRY_RELEASE)
        self.assertIn("max-age=300", response["Cache-Control"])
        self.assertIn("public", response["Cache-Control"])

    @override_settings(
        SENTRY_FRONTEND_DSN="https://pub@o1.ingest.sentry.io/2",
        SENTRY_ENVIRONMENT="staging",
        SENTRY_RELEASE="studymate@abc",
    )
    def test_config_exposes_only_the_frontend_dsn(self):
        with override_settings(SENTRY_DSN="https://secret@o1.ingest.sentry.io/9"):
            body = self.client.get("/api/v1/config/").json()
        self.assertEqual(
            body,
            {
                "environment": "staging",
                "release": "studymate@abc",
                "sentry_dsn": "https://pub@o1.ingest.sentry.io/2",
            },
        )


def _settings_namespace() -> dict:
    """A deep copy of the settings module namespace, for re-running ``apply``."""
    import studymate.settings as module

    return {
        k: (v if callable(v) or k.startswith("__") or type(v).__name__ == "module" else copy.deepcopy(v))
        for k, v in vars(module).items()
        if not k.startswith("_") or k in ("__name__",)
    }


class InfraSettingsTests(SimpleTestCase):
    def test_sentry_ingest_origin(self):
        self.assertEqual(
            sentry_ingest_origin("https://key@o123.ingest.sentry.io/456"),
            "https://o123.ingest.sentry.io",
        )
        self.assertEqual(sentry_ingest_origin("http://k@localhost:9000/1"), "http://localhost:9000")
        for bad in ("", "not a dsn", "ftp://x@h/1", "https://k@h:notaport/1"):
            self.assertEqual(sentry_ingest_origin(bad), "", bad)

    def test_frontend_dsn_origin_is_added_to_the_spa_connect_src(self):
        from studymate.settings_parts import infra

        ns = _settings_namespace()
        env = {"SENTRY_FRONTEND_DSN": "https://pub@o9.ingest.sentry.io/3", "CSP_EXTRA_CONNECT_SRC": ""}
        with mock.patch.dict(os.environ, env):
            infra.apply(ns)
        self.assertEqual(ns["CSP_EXTRA_CONNECT_SRC"], ["https://o9.ingest.sentry.io"])
        self.assertEqual(ns["SENTRY_FRONTEND_DSN"], env["SENTRY_FRONTEND_DSN"])
        # Applying twice (e.g. a reload) does not duplicate the middleware.
        infra.apply(ns)
        self.assertEqual(ns["MIDDLEWARE"].count("studymate.log_context.LogContextMiddleware"), 1)

    def test_csp_middleware_sends_the_extra_origin_to_the_spa(self):
        from django.http import HttpResponse
        from django.test import RequestFactory

        from apps.core.middleware import ContentSecurityPolicyMiddleware

        def view(request):
            response = HttpResponse("ok")
            response.csp_strict = True
            return response

        with override_settings(CSP_EXTRA_CONNECT_SRC=["https://o9.ingest.sentry.io"]):
            middleware = ContentSecurityPolicyMiddleware(view)
        policy = middleware(RequestFactory().get("/"))["Content-Security-Policy"]
        self.assertIn("connect-src 'self' https://o9.ingest.sentry.io;", policy)

    def test_env_example_lists_every_variable_the_settings_read(self):
        base = Path(settings.BASE_DIR)
        sources = [base / "studymate" / "settings.py"]
        sources += sorted((base / "studymate" / "settings_parts").glob("*.py"))
        pattern = re.compile(
            r"""(?:getenv|env_bool|env_int|env_float|environ\.get|\]\()\(?\s*["']([A-Z][A-Z0-9_]+)["']"""
        )
        read = set()
        for source in sources:
            read |= set(pattern.findall(source.read_text(encoding="utf-8")))
        read.discard("MY_SETTING")  # the placeholder in the settings_parts docstrings
        documented = set(
            re.findall(r"^#?\s*([A-Z][A-Z0-9_]+)=", (base / ".env.example").read_text(), re.M)
        )
        self.assertEqual(sorted(read - documented), [])

    def test_secret_key_fallbacks_come_from_the_environment(self):
        from studymate.settings_parts import infra

        ns = _settings_namespace()
        with mock.patch.dict(os.environ, {"DJANGO_SECRET_KEY_FALLBACKS": " old-key-1 , ,old-key-2 "}):
            infra.apply(ns)
        self.assertEqual(ns["SECRET_KEY_FALLBACKS"], ["old-key-1", "old-key-2"])
        with mock.patch.dict(os.environ, {"DJANGO_SECRET_KEY_FALLBACKS": ""}):
            infra.apply(ns)
        self.assertEqual(ns["SECRET_KEY_FALLBACKS"], [])

    def test_hsts_preload_reminder_is_silenced_only_while_preload_is_off(self):
        from studymate.settings_parts import infra

        ns = _settings_namespace()
        ns["SECURE_HSTS_PRELOAD"] = False
        infra.apply(ns)
        infra.apply(ns)
        self.assertEqual(ns["SILENCED_SYSTEM_CHECKS"].count("security.W021"), 1)
        ns = _settings_namespace()
        ns["SECURE_HSTS_PRELOAD"] = True
        ns["SILENCED_SYSTEM_CHECKS"] = []
        infra.apply(ns)
        self.assertNotIn("security.W021", ns["SILENCED_SYSTEM_CHECKS"])


class SentrySetupTests(SimpleTestCase):
    def test_init_gets_release_environment_integrations_and_no_pii(self):
        import studymate.sentry as sentry_module

        with (
            override_settings(
                SENTRY_DSN="https://k@o1.ingest.sentry.io/1",
                SENTRY_ENVIRONMENT="staging",
                SENTRY_RELEASE="studymate@0123456789ab",
                SENTRY_TRACES_SAMPLE_RATE=0.25,
            ),
            mock.patch.object(sentry_module, "_initialised", False),
            mock.patch("sentry_sdk.init") as init,
        ):
            self.assertTrue(sentry_module.setup_sentry())
            self.assertTrue(sentry_module.setup_sentry())  # idempotent
        init.assert_called_once()
        kwargs = init.call_args.kwargs
        self.assertEqual(kwargs["dsn"], "https://k@o1.ingest.sentry.io/1")
        self.assertEqual(kwargs["environment"], "staging")
        self.assertEqual(kwargs["release"], "studymate@0123456789ab")
        self.assertEqual(kwargs["traces_sample_rate"], 0.25)
        self.assertIs(kwargs["send_default_pii"], False)
        names = {type(i).__name__ for i in kwargs["integrations"]}
        self.assertEqual(names, {"DjangoIntegration", "CeleryIntegration"})


class ReleaseTests(SimpleTestCase):
    def test_git_sha_from_a_ref_and_from_packed_refs(self):
        sha = "a" * 40
        with tempfile.TemporaryDirectory() as tmp:
            git = Path(tmp, ".git")
            (git / "refs" / "heads").mkdir(parents=True)
            (git / "HEAD").write_text("ref: refs/heads/main\n")
            (git / "refs" / "heads" / "main").write_text(sha + "\n")
            self.assertEqual(git_sha(Path(tmp)), sha)
            (git / "refs" / "heads" / "main").unlink()
            (git / "packed-refs").write_text(f"# pack-refs\n{'b' * 40} refs/heads/main\n")
            self.assertEqual(git_sha(Path(tmp)), "b" * 40)
            with mock.patch.dict(os.environ, {"SENTRY_RELEASE": ""}):
                self.assertEqual(release_name(Path(tmp)), "studymate@" + "b" * 12)
        self.assertEqual(git_sha(Path("/nonexistent")), "")

    def test_explicit_release_wins(self):
        with mock.patch.dict(os.environ, {"SENTRY_RELEASE": "v1.2.3"}):
            self.assertEqual(release_name(Path("/nonexistent")), "v1.2.3")
        with mock.patch.dict(os.environ, {"SENTRY_RELEASE": ""}):
            self.assertEqual(release_name(Path("/nonexistent")), "studymate@unknown")


class StructuredLogTests(TestCase):
    def _capture(self, logger_name):
        stream = io.StringIO()
        handler = logging.StreamHandler(stream)
        handler.setFormatter(JsonFormatter())
        handler.addFilter(RequestIdFilter())
        logger = logging.getLogger(logger_name)
        logger.addHandler(handler)
        self.addCleanup(logger.removeHandler, handler)
        return stream

    @override_settings(LOG_REQUESTS=True)
    def test_a_real_request_writes_a_json_access_line(self):
        user = User.objects.create_user("logger", "l@example.com", "x-Strong-pass-123")
        self.client.force_login(user)
        stream = self._capture("studymate.request")
        response = self.client.get("/api/courses/")
        self.assertEqual(response.status_code, 200)
        lines = [json.loads(line) for line in stream.getvalue().splitlines() if line.strip()]
        self.assertEqual(len(lines), 1, lines)
        line = lines[0]
        self.assertEqual(line["logger"], "studymate.request")
        self.assertEqual(line["level"], "INFO")
        self.assertEqual(line["path"], "/api/courses/")
        self.assertEqual(line["user_id"], str(user.pk))
        self.assertEqual(line["request_id"], response["X-Request-ID"])
        self.assertEqual(line["status"], 200)
        self.assertEqual(line["method"], "GET")
        self.assertIn("timestamp", line)
        self.assertIn("duration_ms", line)

    @override_settings(LOG_REQUESTS=True)
    def test_anonymous_and_health_requests(self):
        stream = self._capture("studymate.request")
        logging.getLogger("studymate.request").setLevel(logging.INFO)
        self.client.get("/health/")
        self.client.get("/api/config/")
        lines = [json.loads(line) for line in stream.getvalue().splitlines() if line.strip()]
        # /health/ is polled by machines: DEBUG only, so not written at INFO.
        self.assertEqual([line["path"] for line in lines], ["/api/config/"])
        self.assertNotIn("user_id", lines[0])

    @override_settings(LOG_REQUESTS=False)
    def test_access_lines_are_off_unless_asked_for(self):
        stream = self._capture("studymate.request")
        self.client.get("/api/config/")
        self.assertEqual(stream.getvalue(), "")

    def test_records_outside_a_request_carry_no_user_or_path(self):
        record = logging.LogRecord("studymate.x", logging.INFO, __file__, 1, "hi", (), None)
        RequestIdFilter().filter(record)
        payload = json.loads(JsonFormatter().format(record))
        self.assertEqual(set(payload), {"timestamp", "level", "logger", "message"})

    def test_django_request_errors_are_tied_to_their_request(self):
        # django.request logs 4xx/5xx after the middleware chain returned.
        stream = self._capture("django.request")
        response = self.client.get("/api/does-not-exist/", HTTP_X_REQUEST_ID="trace-404")
        self.assertEqual(response.status_code, 404)
        line = json.loads(stream.getvalue().splitlines()[-1])
        self.assertEqual(line["request_id"], "trace-404")
        self.assertEqual(line["path"], "/api/does-not-exist/")
        self.assertEqual(line["status_code"], 404)
        self.assertNotIn("request", line)


class ConnMaxAgeTests(SimpleTestCase):
    """Persistent MySQL connections suit gunicorn, but leak under runserver.

    runserver starts a thread per request and every thread keeps its own
    connection until MySQL's wait_timeout, so a busy dev or e2e server ran into
    "Too many connections".
    """

    def test_runserver_does_not_keep_connections(self):
        from studymate.settings_parts.infra import default_conn_max_age

        self.assertEqual(default_conn_max_age(["manage.py", "runserver", "127.0.0.1:8000"], None), 0)

    def test_app_servers_keep_connections_for_a_minute(self):
        from studymate.settings_parts.infra import default_conn_max_age

        self.assertEqual(default_conn_max_age(["gunicorn", "studymate.wsgi"], None), 60)

    def test_the_environment_wins(self):
        from studymate.settings_parts.infra import default_conn_max_age

        self.assertEqual(default_conn_max_age(["manage.py", "runserver"], "30"), 30)
        self.assertEqual(default_conn_max_age(["gunicorn"], "0"), 0)


class TestLoggingTests(SimpleTestCase):
    def test_tests_do_not_write_to_the_servers_log_file(self):
        # Test runs used to append ~1200 lines of deliberate failures (fake
        # models, invalid ids, rejected requests) to logs/studymate.log,
        # burying the real server's warnings.
        from django.conf import settings

        self.assertEqual(settings.LOGGING["handlers"]["file"]["class"], "logging.NullHandler")

