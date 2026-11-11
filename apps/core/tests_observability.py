"""Tests for the observability helpers.

These are the pieces that are supposed to make a production problem
findable: the request id that ties the log lines of one request
together, the JSON log format a shipper can read, and the error
tracking that stays out of the way when it is not wanted.
"""

from __future__ import annotations

import json
import logging

from django.test import TestCase, override_settings

from studymate.context import get_request_id, request_id_var, set_request_id
from studymate.logging import JsonFormatter, RequestIdFilter


class RequestIdTests(TestCase):
    """The request id."""

    def test_the_middleware_puts_an_id_on_the_request(self):
        response = self.client.get("/health/")
        self.assertIn("X-Request-ID", response.headers)
        self.assertTrue(response.headers["X-Request-ID"])

    def test_the_middleware_keeps_an_id_that_the_client_sent(self):
        response = self.client.get("/health/", headers={"X-Request-ID": "abc-123"})
        self.assertEqual(response.headers["X-Request-ID"], "abc-123")

    def test_the_id_is_empty_outside_a_request(self):
        self.assertEqual(get_request_id(), "")

    def test_the_id_can_be_set_and_read(self):
        token = set_request_id("xyz")
        try:
            self.assertEqual(get_request_id(), "xyz")
        finally:
            request_id_var.reset(token)
        self.assertEqual(get_request_id(), "")


class LogFormatterTests(TestCase):
    """The log formats."""

    def _record(self, **extra):
        record = logging.LogRecord(
            name="studymate.test",
            level=logging.INFO,
            pathname=__file__,
            lineno=1,
            msg="something happened",
            args=(),
            exc_info=None,
        )
        for key, value in extra.items():
            setattr(record, key, value)
        return record

    def test_the_filter_adds_the_request_id(self):
        record = self._record()
        RequestIdFilter().filter(record)
        self.assertEqual(record.request_id, "")

        token = set_request_id("req-42")
        try:
            record = self._record()
            RequestIdFilter().filter(record)
        finally:
            request_id_var.reset(token)
        self.assertEqual(record.request_id, "req-42")

    def test_the_json_formatter_writes_one_json_object(self):
        record = self._record()
        RequestIdFilter().filter(record)
        line = JsonFormatter().format(record)

        payload = json.loads(line)
        self.assertEqual(payload["message"], "something happened")
        self.assertEqual(payload["level"], "INFO")
        self.assertEqual(payload["logger"], "studymate.test")
        self.assertIn("timestamp", payload)

    def test_the_json_formatter_carries_the_request_id(self):
        token = set_request_id("req-42")
        try:
            record = self._record()
            RequestIdFilter().filter(record)
        finally:
            request_id_var.reset(token)
        payload = json.loads(JsonFormatter().format(record))
        self.assertEqual(payload["request_id"], "req-42")

    def test_the_json_formatter_carries_extra_fields(self):
        record = self._record(user_id=7)
        RequestIdFilter().filter(record)
        payload = json.loads(JsonFormatter().format(record))
        self.assertEqual(payload["user_id"], 7)

    def test_the_json_formatter_writes_the_exception(self):
        try:
            raise ValueError("boom")
        except ValueError:
            import sys

            record = logging.LogRecord(
                name="studymate.test",
                level=logging.ERROR,
                pathname=__file__,
                lineno=1,
                msg="it broke",
                args=(),
                exc_info=sys.exc_info(),
            )
        RequestIdFilter().filter(record)
        payload = json.loads(JsonFormatter().format(record))
        self.assertIn("ValueError", payload["exception"])


class SentrySetupTests(TestCase):
    """The error tracking."""

    def test_nothing_happens_without_a_dsn(self):
        from studymate.sentry import setup_sentry

        with override_settings(SENTRY_DSN=""):
            self.assertFalse(setup_sentry())

    def test_a_missing_package_does_not_stop_the_app(self):
        from unittest import mock

        from studymate.sentry import setup_sentry

        with override_settings(SENTRY_DSN="https://key@example.invalid/1"):
            with mock.patch.dict(
                "sys.modules", {"sentry_sdk": None, "sentry_sdk.integrations": None}
            ):
                self.assertFalse(setup_sentry())
