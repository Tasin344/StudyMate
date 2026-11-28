"""Rate-limit replies (429) a student reads.

DRF's own text ("Request was throttled. Expected available in 3186 seconds.")
reached students as it was, and the error envelope dropped the ``Retry-After``
header DRF sets.
"""

from django.test import RequestFactory, SimpleTestCase
from rest_framework.exceptions import Throttled

from .exceptions import custom_exception_handler


class ThrottleMessageTests(SimpleTestCase):
    def handle(self, exc):
        return custom_exception_handler(exc, {"request": RequestFactory().get("/"), "view": None})

    def test_minutes_are_said_in_plain_words_and_retry_after_is_kept(self):
        response = self.handle(Throttled(wait=3186))
        self.assertEqual(response.status_code, 429)
        self.assertEqual(response.data["error"]["code"], "rate_limited")
        message = response.data["error"]["message"]
        self.assertNotIn("throttled", message.lower())
        self.assertNotIn("seconds", message)
        self.assertEqual(message, "You have done this many times in a short while. Please try again in 54 minutes.")
        self.assertEqual(response["Retry-After"], "3186")

    def test_short_and_unknown_waits(self):
        self.assertIn("in 1 minute.", self.handle(Throttled(wait=20)).data["error"]["message"])
        self.assertIn("in 2 hours.", self.handle(Throttled(wait=7200)).data["error"]["message"])
        self.assertEqual(self.handle(Throttled()).data["error"]["message"],
                         "You have done this many times in a short while. Please try again later.")

    def test_a_message_written_for_students_is_kept(self):
        response = self.handle(Throttled(wait=60, detail="You can send 5 support messages an hour."))
        self.assertEqual(response.data["error"]["message"], "You can send 5 support messages an hour.")
