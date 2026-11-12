"""API tests: data export, account deletion, onboarding, the sample course."""

from __future__ import annotations

import io
import json
import zipfile
from datetime import timedelta
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.http import StreamingHttpResponse
from django.test import Client, TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from apps.api.models import ApiToken
from apps.chat.models import ChatSession, Citation, Message
from apps.courses.models import Course
from apps.documents.models import Document
from apps.planner.models import Deadline
from apps.quizzes.models import Flashcard, FlashcardDeck, Question, Quiz, QuizAttempt

from .export import EXCLUDED_MODELS, OWNER_FIELDS, _project_models, export_tables
from .onboarding import SAMPLE_CODE, SAMPLE_FILE

User = get_user_model()
PASSWORD = "StrongPass123!"


def make_study_data(user, tag="a"):
    """A course with one of everything; returns the created objects."""
    course = Course.objects.create(owner=user, code=f"CSE-{tag}", title=f"Course {tag}")
    name = default_storage.save(f"documents/{user.pk}/notes-{tag}.txt", ContentFile(b"hello " + tag.encode()))
    document = Document.objects.create(
        owner=user, course=course, title=f"Notes {tag}", original_filename=f"notes-{tag}.txt",
        file=name, file_type=Document.FileType.TXT, file_size=7, status=Document.Status.READY,
    )
    session = ChatSession.objects.create(user=user, course=course, title=f"Chat {tag}")
    question = Message.objects.create(session=session, role=Message.Role.USER, content=f"What is {tag}?")
    answer = Message.objects.create(session=session, role=Message.Role.ASSISTANT, content="An answer.")
    citation = Citation.objects.create(message=answer, document=document, document_title=document.title)
    quiz = Quiz.objects.create(user=user, course=course, title=f"Quiz {tag}")
    quiz_question = Question.objects.create(quiz=quiz, text="2+2?", options=["3", "4"], correct_index=1)
    attempt = QuizAttempt.objects.create(quiz=quiz, user=user, course=course, score=1, percentage=100)
    deck = FlashcardDeck.objects.create(user=user, course=course, title=f"Deck {tag}")
    card = Flashcard.objects.create(
        deck=deck, user=user, front="Front", back="Back", repetitions=3, interval_days=6,
        next_review_at=timezone.now() + timedelta(days=6),
    )
    deadline = Deadline.objects.create(user=user, course=course, title="Exam", due_at=timezone.now())
    from apps.ai_engine.models import Note

    note = Note.objects.create(user=user, course=course, title=f"Note {tag}", body="Body")
    return {
        "course": course, "document": document, "session": session, "question": question,
        "answer": answer, "citation": citation, "quiz": quiz, "quiz_question": quiz_question,
        "attempt": attempt, "deck": deck, "card": card, "deadline": deadline, "note": note,
    }


class AccountTestCase(TestCase):
    def setUp(self):
        super().setUp()
        cache.clear()
        self.addCleanup(cache.clear)
        self.user = User.objects.create_user(username="erin", email="erin@test.com", password=PASSWORD)
        self.client = APIClient()
        self.client.force_authenticate(self.user)

    def tearDown(self):
        for document in Document.objects.all():
            if document.file:
                default_storage.delete(document.file.name)
        super().tearDown()


class ExportTests(AccountTestCase):
    def download(self, client=None):
        response = (client or self.client).get("/api/account/export/")
        self.assertEqual(response.status_code, 200)
        self.assertIsInstance(response, StreamingHttpResponse)
        self.assertEqual(response["Content-Type"], "application/zip")
        self.assertIn("attachment;", response["Content-Disposition"])
        return zipfile.ZipFile(io.BytesIO(b"".join(response.streaming_content)))

    def test_it_needs_a_signed_in_user(self):
        self.assertEqual(APIClient().get("/api/account/export/").status_code, 401)

    def test_the_archive_holds_every_kind_of_record_and_the_files(self):
        mine = make_study_data(self.user)
        archive = self.download()
        names = set(archive.namelist())
        for expected in (
            "README.txt", "profile.json",
            "data/courses/course.json", "data/documents/document.json",
            "data/chat/chatsession.json", "data/chat/message.json", "data/chat/citation.json",
            "data/quizzes/quiz.json", "data/quizzes/question.json", "data/quizzes/quizattempt.json",
            "data/quizzes/flashcarddeck.json", "data/quizzes/flashcard.json",
            "data/planner/deadline.json", "data/ai_engine/note.json", "data/core/usageevent.json",
        ):
            self.assertIn(expected, names)

        file_entry = f"documents/{mine['document'].pk}/notes-a.txt"
        self.assertIn(file_entry, names)
        self.assertEqual(archive.read(file_entry), b"hello a")

        profile = json.loads(archive.read("profile.json"))
        self.assertEqual(profile["username"], "erin")
        self.assertNotIn("password", profile)
        self.assertFalse(profile["email_verified"])

        messages = json.loads(archive.read("data/chat/message.json"))
        self.assertEqual({m["content"] for m in messages}, {"What is a?", "An answer."})
        citations = json.loads(archive.read("data/chat/citation.json"))
        self.assertEqual(citations[0]["message_id"], str(mine["answer"].pk))
        cards = json.loads(archive.read("data/quizzes/flashcard.json"))
        self.assertEqual(cards[0]["repetitions"], 3)
        self.assertEqual(cards[0]["interval_days"], 6)
        self.assertIsNotNone(cards[0]["next_review_at"])
        questions = json.loads(archive.read("data/quizzes/question.json"))
        self.assertEqual(questions[0]["options"], ["3", "4"])
        self.assertIn("notes-a.txt", archive.read("README.txt").decode())

    def test_nothing_of_another_account_and_no_secrets_leak(self):
        make_study_data(self.user, "a")
        stranger = User.objects.create_user(username="zed", email="zed@test.com", password=PASSWORD)
        theirs = make_study_data(stranger, "z")
        ApiToken.issue(self.user)
        archive = self.download()
        blob = b"".join(archive.read(name) for name in archive.namelist())
        self.assertNotIn(b"What is z?", blob)
        self.assertNotIn(str(theirs["course"].pk).encode(), blob)
        self.assertNotIn(b"hello z", blob)
        self.assertNotIn(self.user.password.encode(), blob)
        self.assertNotIn(b"key_hash", blob)
        self.assertFalse(any(name.startswith("data/api/") for name in archive.namelist()))

    def test_every_model_owned_by_a_user_is_discovered(self):
        user_model = get_user_model()
        owned = {
            m for m in _project_models()
            if m is not user_model and m._meta.label_lower not in EXCLUDED_MODELS
            and any((f.many_to_one or f.one_to_one) and f.name in OWNER_FIELDS
                    and f.related_model is user_model
                    for f in m._meta.concrete_fields)
        }
        tables = {t.model: t for t in export_tables()}
        self.assertTrue(owned)
        self.assertLessEqual(owned, set(tables))
        self.assertEqual(tables[Message].lookup, "session__user")
        self.assertEqual(tables[Question].lookup, "quiz__user")
        self.assertIn(Citation, tables)
        # One-to-one settings rows (e.g. notification preferences) are the user's data too.
        labels = {m._meta.label_lower for m in tables}
        self.assertIn("notifications.notificationpreference", labels)

    def test_a_browser_session_can_download_it(self):
        # Session auth hands the view a lazy user object; the export must cope.
        make_study_data(self.user)
        browser = Client()
        browser.force_login(self.user)
        archive = self.download(browser)
        self.assertIn("profile.json", archive.namelist())
        self.assertIsNone(archive.testzip())

    def test_the_avatar_is_included(self):
        name = default_storage.save(f"avatars/{self.user.pk}.png", ContentFile(b"\x89PNG fake"))
        self.addCleanup(default_storage.delete, name)
        User.objects.filter(pk=self.user.pk).update(avatar=name)
        self.user.refresh_from_db()
        archive = self.download()
        avatar = [n for n in archive.namelist() if n.startswith("profile/")]
        self.assertEqual(len(avatar), 1)
        self.assertEqual(archive.read(avatar[0]), b"\x89PNG fake")

    def test_a_missing_file_is_listed_instead_of_breaking_the_export(self):
        mine = make_study_data(self.user)
        default_storage.delete(mine["document"].file.name)
        archive = self.download()
        self.assertIn("MISSING_FILES.txt", archive.namelist())
        self.assertIsNone(archive.testzip())

    def test_exports_are_limited_to_three_an_hour(self):
        for _ in range(3):
            self.assertEqual(self.client.get("/api/account/export/").status_code, 200)
        self.assertEqual(self.client.get("/api/account/export/").status_code, 429)


class DeleteAccountTests(AccountTestCase):
    url = "/api/account/delete/"

    def test_it_needs_a_signed_in_user(self):
        self.assertEqual(APIClient().post(self.url, {}, format="json").status_code, 401)

    def test_the_password_and_the_confirmation_word_are_required(self):
        wrong_password = self.client.post(self.url, {"password": "nope", "confirm": "DELETE"}, format="json")
        self.assertEqual(wrong_password.status_code, 400)
        self.assertIn("password", wrong_password.data)
        wrong_word = self.client.post(self.url, {"password": PASSWORD, "confirm": "delete"}, format="json")
        self.assertEqual(wrong_word.status_code, 400)
        self.assertIn("confirm", wrong_word.data)
        self.assertTrue(User.objects.filter(pk=self.user.pk).exists())

    def test_everything_is_removed_including_files_and_vectors(self):
        mine = make_study_data(self.user)
        other = User.objects.create_user(username="keep", email="keep@test.com", password=PASSWORD)
        theirs = make_study_data(other, "k")
        avatar = default_storage.save(f"avatars/{self.user.pk}.png", ContentFile(b"img"))
        User.objects.filter(pk=self.user.pk).update(avatar=avatar)
        ApiToken.issue(self.user)
        file_name = mine["document"].file.name
        self.assertTrue(default_storage.exists(file_name))

        with mock.patch("apps.ai_engine.vector_store.VectorStore") as store, \
                self.captureOnCommitCallbacks(execute=True):
            response = self.client.post(self.url, {"password": PASSWORD, "confirm": "DELETE"}, format="json")

        self.assertEqual(response.status_code, 200, response.data)
        self.assertFalse(User.objects.filter(pk=self.user.pk).exists())
        for model, field in ((Course, "owner"), (Document, "owner"), (ChatSession, "user"),
                             (Quiz, "user"), (FlashcardDeck, "user"), (Flashcard, "user"),
                             (Deadline, "user"), (ApiToken, "user")):
            self.assertFalse(model.objects.filter(**{f"{field}_id": self.user.pk}).exists(), model)
        self.assertFalse(Message.objects.filter(pk=mine["question"].pk).exists())
        self.assertFalse(Citation.objects.filter(pk=mine["citation"].pk).exists())
        self.assertFalse(Question.objects.filter(pk=mine["quiz_question"].pk).exists())
        self.assertFalse(default_storage.exists(file_name))
        self.assertFalse(default_storage.exists(avatar))
        store.return_value.delete_course.assert_called_once_with(str(mine["course"].pk))
        store.return_value.delete_document.assert_called_once_with(str(mine["document"].pk))
        # The other account is untouched.
        self.assertTrue(Document.objects.filter(pk=theirs["document"].pk).exists())
        self.assertTrue(default_storage.exists(theirs["document"].file.name))

    def test_the_session_ends_with_the_account(self):
        browser = Client()
        browser.force_login(self.user)
        response = browser.post(self.url, {"password": PASSWORD, "confirm": "DELETE"},
                                content_type="application/json")
        self.assertEqual(response.status_code, 200)
        self.assertIn(browser.get("/api/auth/profile/").status_code, (401, 403))

    def test_staff_accounts_cannot_delete_themselves_here(self):
        self.user.is_staff = True
        self.user.save()
        response = self.client.post(self.url, {"password": PASSWORD, "confirm": "DELETE"}, format="json")
        self.assertEqual(response.status_code, 403)
        self.assertTrue(User.objects.filter(pk=self.user.pk).exists())

    def test_password_guessing_is_rate_limited(self):
        for _ in range(10):
            self.client.post(self.url, {"password": "guess", "confirm": "DELETE"}, format="json")
        response = self.client.post(self.url, {"password": PASSWORD, "confirm": "DELETE"}, format="json")
        self.assertEqual(response.status_code, 429)
        self.assertTrue(User.objects.filter(pk=self.user.pk).exists())


class OnboardingTests(AccountTestCase):
    url = "/api/account/onboarding/"

    def ticks(self):
        data = self.client.get(self.url).data
        return {step["key"]: step["done"] for step in data["steps"]}, data

    def test_it_needs_a_signed_in_user(self):
        self.assertEqual(APIClient().get(self.url).status_code, 401)

    def test_a_new_account_has_nothing_ticked(self):
        ticks, data = self.ticks()
        self.assertEqual(ticks, {"course": False, "upload": False, "tutor": False, "quiz": False})
        self.assertEqual((data["completed"], data["total"]), (0, 4))
        self.assertTrue(data["show"])
        self.assertIsNone(data["sample_course"])
        self.assertTrue(all(step["href"].startswith("#/") for step in data["steps"]))

    def test_ticks_follow_real_data(self):
        course = Course.objects.create(owner=self.user, code="CSE-1", title="One")
        self.assertEqual(self.ticks()[0]["course"], True)
        Document.objects.create(owner=self.user, course=course, title="d", original_filename="d.txt",
                                file="documents/x/d.txt", file_type="txt")
        session = ChatSession.objects.create(user=self.user, course=course)
        Message.objects.create(session=session, role=Message.Role.ASSISTANT, content="hi")
        ticks, _ = self.ticks()
        self.assertTrue(ticks["upload"])
        self.assertFalse(ticks["tutor"])  # only the student's own question counts
        Message.objects.create(session=session, role=Message.Role.USER, content="q")
        quiz = Quiz.objects.create(user=self.user, course=course, title="q")
        QuizAttempt.objects.create(quiz=quiz, user=self.user, course=course)
        ticks, data = self.ticks()
        self.assertTrue(all(ticks.values()))
        self.assertTrue(data["complete"])
        self.assertFalse(data["show"])

    def test_another_users_data_ticks_nothing(self):
        other = User.objects.create_user(username="o", email="o@test.com", password=PASSWORD)
        make_study_data(other, "o")
        self.assertFalse(any(self.ticks()[0].values()))

    def test_the_checklist_can_be_dismissed_and_restored(self):
        response = self.client.patch(self.url, {"dismissed": True}, format="json")
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.data["dismissed"])
        self.assertFalse(response.data["show"])
        self.user.refresh_from_db()
        self.assertIsNotNone(self.user.onboarding_dismissed_at)
        self.assertIsNotNone(self.client.get("/api/auth/profile/").data["onboarding_dismissed_at"])

        response = self.client.patch(self.url, {"dismissed": False}, format="json")
        self.assertTrue(response.data["show"])
        self.assertEqual(self.client.patch(self.url, {}, format="json").status_code, 400)


class SampleCourseTests(AccountTestCase):
    url = "/api/account/sample-course/"

    def test_it_needs_a_signed_in_user(self):
        self.assertEqual(APIClient().post(self.url).status_code, 401)

    def test_the_sample_course_is_created_once_per_user(self):
        with mock.patch("apps.documents.queue.enqueue_processing") as enqueue:
            first = self.client.post(self.url)
            second = self.client.post(self.url)
        self.assertEqual(first.status_code, 201, first.data)
        self.assertEqual(second.status_code, 200)
        self.assertFalse(second.data["created"])
        self.assertEqual(first.data["course"]["id"], second.data["course"]["id"])
        self.assertEqual(Course.objects.filter(owner=self.user, code=SAMPLE_CODE).count(), 1)
        course = Course.objects.get(owner=self.user, code=SAMPLE_CODE)
        self.assertEqual(f"{course.code} - {course.title}", "SAMPLE 101 - How to study with StudyMate")

        document = Document.objects.get(course=course)
        self.assertEqual(document.owner, self.user)
        self.assertEqual(document.file_type, Document.FileType.TXT)
        with document.file.open("rb") as handle:
            self.assertEqual(handle.read(), SAMPLE_FILE.read_bytes())
        enqueue.assert_called_once_with(document)

        other = User.objects.create_user(username="o2", email="o2@test.com", password=PASSWORD)
        other_client = APIClient()
        other_client.force_authenticate(other)
        with mock.patch("apps.documents.queue.enqueue_processing"):
            self.assertEqual(other_client.post(self.url).status_code, 201)

    def test_the_sample_does_not_tick_the_own_course_steps(self):
        with mock.patch("apps.documents.queue.enqueue_processing"):
            self.client.post(self.url)
        data = self.client.get("/api/account/onboarding/").data
        ticks = {step["key"]: step["done"] for step in data["steps"]}
        self.assertFalse(ticks["course"])
        self.assertFalse(ticks["upload"])
        self.assertEqual(data["sample_course"]["code"], SAMPLE_CODE)

    def test_the_sample_document_is_chunked_by_the_normal_pipeline(self):
        response = self.client.post(self.url)
        self.assertEqual(response.status_code, 201)
        document = Document.objects.get(course_id=response.data["course"]["id"])
        document.refresh_from_db()
        self.assertEqual(document.status, Document.Status.READY, document.status_message)
        self.assertGreater(document.chunk_count, 0)


class PolicyEndpointTests(TestCase):
    def test_the_policy_numbers_are_public_and_follow_the_settings(self):
        from django.test import override_settings

        with override_settings(RETENTION_INACTIVE_DAYS=365, RETENTION_CHAT_DAYS=90, GEMINI_API_KEY=""):
            data = APIClient().get("/api/account/policy/").json()
        self.assertEqual(data["retention"]["inactive_days"], 365)
        self.assertEqual(data["retention"]["chat_days"], 90)
        self.assertEqual(data["retention"]["unverified_days"], 30)
        self.assertIs(data["gemini_enabled"], False)
        self.assertNotIn("GEMINI_API_KEY", str(data))
