"""Django admin: every model is registered, every page renders, actions work."""

from __future__ import annotations

from datetime import timedelta
from unittest import mock

from django.apps import apps
from django.contrib import admin
from django.contrib.auth import get_user_model
from django.core.files.base import ContentFile
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from apps.chat.models import ChatSession, Message
from apps.courses.models import Course
from apps.documents.models import Document
from apps.planner.models import Assignment, Deadline
from apps.quizzes.models import Flashcard, FlashcardDeck, Question, Quiz


def project_models():
    return [
        m for m in apps.get_models()
        if m.__module__.startswith("apps.") and not m._meta.auto_created and not m._meta.abstract
    ]


class AdminTestData:
    """Builds one row for most models so change pages can be opened."""

    @classmethod
    def build(cls):
        User = get_user_model()
        cls.admin_user = User.objects.create_superuser("root", "root@example.com", "x-Strong-pass-123")
        cls.student = User.objects.create_user("stud", "stud@example.com", "x-Strong-pass-123")
        cls.course = Course.objects.create(owner=cls.student, code="CSE 101", title="Intro")
        cls.document = Document(owner=cls.student, course=cls.course, title="Notes", original_filename="n.txt",
                                file_type=Document.FileType.TXT, file_size=5, status=Document.Status.FAILED)
        cls.document.file.save("n.txt", ContentFile(b"hello"), save=False)
        cls.document.save()
        cls.session = ChatSession.objects.create(user=cls.student, course=cls.course, title="Chat")
        Message.objects.create(session=cls.session, role="user", content="What is RAG?")
        cls.quiz = Quiz.objects.create(user=cls.student, course=cls.course, title="Quiz 1")
        Question.objects.create(quiz=cls.quiz, text="Q?", options=["a", "b"], correct_index=0)
        cls.deck = FlashcardDeck.objects.create(user=cls.student, course=cls.course, title="Deck")
        Flashcard.objects.create(deck=cls.deck, user=cls.student, front="f", back="b")
        Deadline.objects.create(user=cls.student, course=cls.course, title="Exam", due_at=timezone.now() + timedelta(days=3))
        Assignment.objects.create(user=cls.student, course=cls.course, title="Lab", due_at=timezone.now() + timedelta(days=2))


class AdminCoverageTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        AdminTestData.build.__func__(cls)

    def setUp(self):
        self.client.force_login(self.admin_user)

    def test_every_project_model_is_registered(self):
        missing = [m._meta.label for m in project_models() if not admin.site.is_registered(m)]
        self.assertEqual(missing, [], f"register these models in their app's admin.py: {missing}")

    def test_every_changelist_change_and_search_page_renders(self):
        for model in project_models():
            if not admin.site.is_registered(model):
                continue
            info = (model._meta.app_label, model._meta.model_name)
            with self.subTest(model=model._meta.label):
                url = reverse("admin:%s_%s_changelist" % info)
                self.assertEqual(self.client.get(url).status_code, 200, url)
                self.assertEqual(self.client.get(url, {"q": "a"}).status_code, 200, url + "?q=a")
                obj = model._default_manager.first()
                if obj is not None:
                    change = reverse("admin:%s_%s_change" % info, args=[obj.pk])
                    self.assertEqual(self.client.get(change).status_code, 200, change)

    def test_admin_is_branded(self):
        self.assertEqual(admin.site.site_header, "StudyMate admin")
        self.assertContains(self.client.get(reverse("admin:index")), "StudyMate admin")

    def test_student_cannot_open_admin(self):
        self.client.force_login(self.student)
        response = self.client.get(reverse("admin:index"))
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("admin:login"), response["Location"])

    def test_user_list_never_shows_password_hashes(self):
        body = self.client.get(reverse("admin:accounts_user_changelist")).content.decode()
        self.assertNotIn(self.student.password, body)


class AdminActionTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        AdminTestData.build.__func__(cls)

    def setUp(self):
        self.client.force_login(self.admin_user)

    def _action(self, model_label, action, pks):
        app_label, model_name = model_label.split(".")
        url = reverse(f"admin:{app_label}_{model_name}_changelist")
        return self.client.post(url, {"action": action, admin.helpers.ACTION_CHECKBOX_NAME: [str(pk) for pk in pks]})

    def test_export_selected_as_csv(self):
        response = self._action("courses.course", "export_as_csv", [self.course.pk])
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "text/csv; charset=utf-8")
        self.assertIn("attachment;", response["Content-Disposition"])
        text = b"".join(response.streaming_content).decode()
        self.assertIn("CSE 101", text)
        self.assertNotIn("password", text.lower())

    def test_deactivate_and_reactivate_users(self):
        self._action("accounts.user", "deactivate_users", [self.student.pk])
        self.student.refresh_from_db()
        self.assertFalse(self.student.is_active)
        self._action("accounts.user", "reactivate_users", [self.student.pk])
        self.student.refresh_from_db()
        self.assertTrue(self.student.is_active)

    def test_deactivate_never_touches_superusers_or_yourself(self):
        self._action("accounts.user", "deactivate_users", [self.admin_user.pk])
        self.admin_user.refresh_from_db()
        self.assertTrue(self.admin_user.is_active)

    def test_reprocess_documents_requeues_them(self):
        with mock.patch("apps.documents.admin.enqueue_processing") as enqueue:
            self._action("documents.document", "reprocess_documents", [self.document.pk])
        enqueue.assert_called_once()
        self.document.refresh_from_db()
        self.assertEqual(self.document.status, Document.Status.PENDING)


class AdminQueryCountTests(TestCase):
    """Changelists must not run one query per row (N+1)."""

    @classmethod
    def setUpTestData(cls):
        AdminTestData.build.__func__(cls)

    def setUp(self):
        self.client.force_login(self.admin_user)

    def _count(self, url):
        with CaptureQueriesContext(connection) as ctx:
            self.assertEqual(self.client.get(url).status_code, 200)
        return len(ctx.captured_queries)

    def test_quiz_and_deck_changelists_are_constant_in_rows(self):
        for url, make in [
            (reverse("admin:quizzes_quiz_changelist"),
             lambda i: Quiz.objects.create(user=self.student, course=self.course, title=f"Q{i}")),
            (reverse("admin:quizzes_flashcarddeck_changelist"),
             lambda i: FlashcardDeck.objects.create(user=self.student, course=self.course, title=f"D{i}")),
            (reverse("admin:documents_document_changelist"), None),
            (reverse("admin:chat_message_changelist"), None),
        ]:
            with self.subTest(url=url):
                before = self._count(url)
                if make:
                    for i in range(6):
                        make(i)
                else:
                    continue
                self.assertEqual(self._count(url), before, f"{url} runs extra queries per row")
