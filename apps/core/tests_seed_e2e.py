"""``seed_e2e``: accounts and study material for the Playwright suite."""

from __future__ import annotations

import os
from io import StringIO
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase, override_settings

from apps.accounts.services import is_email_verified
from apps.courses.models import Course
from apps.documents.models import Document

ENQUEUE = "apps.core.management.commands.seed_e2e.enqueue_processing"
SHOWCASE = "apps.learner.showcase.seed.seed"
USERNAMES = ("e2e_student", "e2e_staff", "e2e_friend")


def run(**env):
    out = StringIO()
    with mock.patch.dict(os.environ, env, clear=False):
        call_command("seed_e2e", stdout=out)
    return out.getvalue()


@override_settings(DEBUG=True)
class SeedE2eTests(TestCase):
    def setUp(self):
        patcher = mock.patch.dict(os.environ, {}, clear=False)
        patcher.start()
        self.addCleanup(patcher.stop)
        os.environ.pop("E2E_ALLOW", None)
        os.environ.pop("E2E_PASSWORD", None)
        enqueue = mock.patch(ENQUEUE)
        self.enqueue = enqueue.start()
        self.addCleanup(enqueue.stop)
        # The showcase course has its own tests (apps/learner/tests/test_showcase_seed.py).
        showcase = mock.patch(SHOWCASE, return_value=mock.Mock(concepts=30, edges=31))
        self.showcase = showcase.start()
        self.addCleanup(showcase.stop)

    @override_settings(DEBUG=False)
    def test_refuses_without_debug_or_allow_flag(self):
        with self.assertRaisesMessage(CommandError, "E2E_ALLOW"):
            run(E2E_PASSWORD="Secret-pass-123")
        self.assertFalse(get_user_model().objects.filter(username__in=USERNAMES).exists())

    @override_settings(DEBUG=False)
    def test_allow_flag_permits_running_without_debug(self):
        run(E2E_PASSWORD="Secret-pass-123", E2E_ALLOW="1")
        self.assertEqual(get_user_model().objects.filter(username__in=USERNAMES).count(), 3)

    def test_requires_password_from_environment(self):
        with self.assertRaisesMessage(CommandError, "E2E_PASSWORD"):
            run()
        with self.assertRaisesMessage(CommandError, "E2E_PASSWORD"):
            run(E2E_PASSWORD="   ")

    def test_creates_verified_users_with_accepted_terms(self):
        output = run(E2E_PASSWORD="Secret-pass-123")
        User = get_user_model()
        for username in USERNAMES:
            user = User.objects.get(username=username)
            self.assertTrue(user.check_password("Secret-pass-123"), username)
            self.assertTrue(is_email_verified(user), username)
            self.assertIsNotNone(user.terms_accepted_at, username)
            self.assertFalse(user.is_superuser, username)
        self.assertTrue(User.objects.get(username="e2e_staff").is_staff)
        self.assertFalse(User.objects.get(username="e2e_student").is_staff)
        self.assertFalse(User.objects.get(username="e2e_friend").is_staff)
        self.assertNotIn("Secret-pass-123", output)

    def test_seeds_course_with_txt_and_multi_page_pdf(self):
        run(E2E_PASSWORD="Secret-pass-123")
        student = get_user_model().objects.get(username="e2e_student")
        course = Course.objects.get(owner=student)
        docs = {d.file_type: d for d in Document.objects.filter(owner=student, course=course)}
        self.assertEqual(set(docs), {"txt", "pdf"})
        self.assertTrue(docs["pdf"].file.read().startswith(b"%PDF"))
        docs["txt"].file.open("rb")
        self.assertIn(b"photosynthesis", docs["txt"].file.read().lower())
        self.assertEqual(self.enqueue.call_count, 2)

    def test_is_idempotent_and_updates_the_password(self):
        run(E2E_PASSWORD="Secret-pass-123")
        run(E2E_PASSWORD="Other-pass-456")
        User = get_user_model()
        self.assertEqual(User.objects.filter(username__in=USERNAMES).count(), 3)
        student = User.objects.get(username="e2e_student")
        self.assertTrue(student.check_password("Other-pass-456"))
        self.assertEqual(Course.objects.filter(owner=student).count(), 1)
        self.assertEqual(Document.objects.filter(owner=student).count(), 2)
        # Documents still pending from the first run are queued again; ready ones are not.
        Document.objects.filter(owner=student).update(status=Document.Status.READY)
        self.enqueue.reset_mock()
        run(E2E_PASSWORD="Other-pass-456")
        self.enqueue.assert_not_called()

    def test_accounts_have_distinct_first_names(self):
        """Groups and share links show first names only: the journeys tell the accounts apart by them."""
        User = get_user_model()
        User.objects.create_user("e2e_friend", "old@e2e.test", full_name="E2E Friend")
        run(E2E_PASSWORD="Secret-pass-123")
        names = dict(User.objects.filter(username__in=USERNAMES).values_list("username", "full_name"))
        self.assertEqual(names, {"e2e_student": "Stella Student", "e2e_staff": "Stan Staff", "e2e_friend": "Frida Friend"})

    def test_seeds_the_showcase_course_for_the_contribution_journeys(self):
        """Two copies: one only looked at, one whose demo quiz the journeys take (so they never disturb each other)."""
        run(E2E_PASSWORD="Secret-pass-123")
        User = get_user_model()
        accounts = [User.objects.get(username=name) for name in ("e2e_showcase", "e2e_showcase_quiz", "e2e_showcase_quiz_m")]
        for account in accounts:
            self.assertTrue(account.check_password("Secret-pass-123"))
        self.assertEqual([c.args[0] for c in self.showcase.call_args_list], accounts)
        self.assertTrue(all(c.kwargs["reset"] for c in self.showcase.call_args_list))

    def test_skip_documents_flag(self):
        out = StringIO()
        with mock.patch.dict(os.environ, {"E2E_PASSWORD": "Secret-pass-123"}):
            call_command("seed_e2e", "--skip-documents", stdout=out)
        self.assertFalse(Document.objects.exists())
        self.enqueue.assert_not_called()
