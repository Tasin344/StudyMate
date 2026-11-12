"""Share links: create, public preview, revoke, expiry and import with a fresh schedule."""

from __future__ import annotations

from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from apps.courses.models import Course
from apps.documents.models import Document
from apps.quizzes.models import Flashcard, FlashcardDeck, Question, Quiz, QuizAttempt, ShareLink

User = get_user_model()


class SharingTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.owner = User.objects.create_user("olga", "olga@example.com", "pw-12345678", first_name="Olga Maria")
        self.friend = User.objects.create_user("finn", "finn@example.com", "pw-12345678")
        self.course = Course.objects.create(owner=self.owner, code="BIO1", title="Biology")
        self.friend_course = Course.objects.create(owner=self.friend, code="BIO-F", title="Biology (Finn)")
        self.document = Document.objects.create(
            owner=self.owner, course=self.course, title="notes.pdf", original_filename="notes.pdf", file_type="pdf"
        )
        self.quiz = Quiz.objects.create(user=self.owner, course=self.course, title="Cells quiz", topic_tags=["cells", "energy"])
        Question.objects.create(
            quiz=self.quiz, text="What makes ATP?", options=["Mitochondria", "Nucleus"], correct_index=0,
            topic="energy", source_document=self.document, source_page=2, order=0,
        )
        Question.objects.create(
            quiz=self.quiz, text="Explain osmosis.", question_type="short_answer", options=[],
            answer_text="Water crosses a membrane", rubric="water\nmembrane", order=1,
        )
        QuizAttempt.objects.create(quiz=self.quiz, user=self.owner, course=self.course, score=1)
        self.deck = FlashcardDeck.objects.create(user=self.owner, course=self.course, title="Cell cards")
        reviewed = timezone.now() - timedelta(days=3)
        for i in range(3):
            Flashcard.objects.create(
                deck=self.deck, user=self.owner, front=f"Front {i}", back=f"Back {i}", topic="cells",
                repetitions=4, interval_days=20, ease_factor=2.9, lapses=1,
                last_reviewed_at=reviewed, next_review_at=timezone.now() + timedelta(days=17),
                source_document=self.document, source_page=1,
            )

    def share(self, kind="quiz", obj=None, user=None, **extra):
        self.client.force_authenticate(user or self.owner)
        obj = obj or (self.quiz if kind == "quiz" else self.deck)
        return self.client.post("/api/shares/", {"kind": kind, "id": str(obj.id), **extra}, format="json")

    def test_owner_creates_one_active_link_per_item(self):
        first = self.share()
        self.assertEqual(first.status_code, 201, first.content)
        token = first.json()["token"]
        self.assertGreaterEqual(len(token), 20)
        again = self.share()
        self.assertEqual((again.status_code, again.json()["token"]), (200, token))
        self.assertEqual(ShareLink.objects.count(), 1)

    def test_non_owner_cannot_share(self):
        response = self.share(user=self.friend)
        self.assertEqual(response.status_code, 404)
        self.assertEqual(self.share(kind="note").status_code, 400)
        self.client.force_authenticate(None)
        self.assertIn(self.client.post("/api/shares/", {"kind": "quiz", "id": str(self.quiz.id)}, format="json").status_code, (401, 403))

    def test_public_preview_has_no_answers(self):
        token = self.share().json()["token"]
        self.client.force_authenticate(None)
        response = self.client.get(f"/api/shares/{token}/")
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(
            (body["title"], body["kind"], body["item_count"], body["owner_name"], body["topics"]),
            ("Cells quiz", "quiz", 2, "Olga", ["cells", "energy"]),
        )
        flat = str(body)
        for secret in ("Mitochondria", "Water crosses", "olga@example.com", "olga'"):
            self.assertNotIn(secret, flat)
        deck_token = self.share(kind="deck").json()["token"]
        self.client.force_authenticate(None)
        deck = self.client.get(f"/api/shares/{deck_token}/").json()
        self.assertEqual((deck["item_count"], deck["topics"], deck["sample"][0]), (3, ["cells"], "Front 0"))
        self.assertNotIn("Back 0", str(deck))

    def test_revoke_is_owner_only_and_hides_the_link(self):
        token = self.share().json()["token"]
        self.client.force_authenticate(self.friend)
        self.assertEqual(self.client.delete(f"/api/shares/{token}/").status_code, 404)
        self.client.force_authenticate(self.owner)
        self.assertEqual(self.client.delete(f"/api/shares/{token}/").status_code, 204)
        self.assertEqual(self.client.get(f"/api/shares/{token}/").status_code, 404)
        self.client.force_authenticate(self.friend)
        response = self.client.post(f"/api/shares/{token}/import/", {"course": str(self.friend_course.id)}, format="json")
        self.assertEqual(response.status_code, 404)
        # Sharing again makes a new link; the revoked token stays dead.
        self.assertNotEqual(self.share().json()["token"], token)

    def test_expired_and_deleted_links_are_gone(self):
        token = self.share(expires_in_days=1).json()["token"]
        link = ShareLink.objects.get(token=token)
        self.assertIsNotNone(link.expires_at)
        ShareLink.objects.filter(pk=link.pk).update(expires_at=timezone.now() - timedelta(minutes=1))
        self.assertEqual(self.client.get(f"/api/shares/{token}/").status_code, 404)
        deck_token = self.share(kind="deck").json()["token"]
        self.deck.delete()
        self.assertEqual(self.client.get(f"/api/shares/{deck_token}/").status_code, 404)

    def test_import_deck_starts_a_fresh_schedule(self):
        token = self.share(kind="deck").json()["token"]
        self.client.force_authenticate(self.friend)
        response = self.client.post(f"/api/shares/{token}/import/", {"course": str(self.friend_course.id)}, format="json")
        self.assertEqual(response.status_code, 201, response.content)
        copy = FlashcardDeck.objects.get(pk=response.json()["id"])
        self.assertEqual((copy.user, copy.course, copy.title), (self.friend, self.friend_course, "Cell cards"))
        cards = list(copy.cards.all())
        self.assertEqual(len(cards), 3)
        for card in cards:
            self.assertEqual(card.user, self.friend)
            self.assertEqual((card.repetitions, card.interval_days, card.ease_factor, card.lapses), (0, 0, 2.5, 0))
            self.assertIsNone(card.last_reviewed_at)
            self.assertLessEqual(card.next_review_at, timezone.now())
            self.assertIsNone(card.source_document)
        self.assertEqual(ShareLink.objects.get(token=token).import_count, 1)
        # The original is untouched.
        self.assertEqual(self.deck.cards.filter(repetitions=4).count(), 3)

    def test_import_quiz_copies_answer_keys_but_not_attempts(self):
        token = self.share().json()["token"]
        self.client.force_authenticate(self.friend)
        response = self.client.post(f"/api/shares/{token}/import/", {"course": str(self.friend_course.id)}, format="json")
        self.assertEqual(response.status_code, 201, response.content)
        copy = Quiz.objects.get(pk=response.json()["id"])
        self.assertEqual((copy.user, copy.source, copy.attempts.count()), (self.friend, Quiz.Source.SHARED, 0))
        questions = list(copy.questions.order_by("order"))
        self.assertEqual((questions[0].correct_index, questions[0].source_document, questions[0].source_page), (0, None, None))
        self.assertEqual((questions[1].question_type, questions[1].answer_text), ("short_answer", "Water crosses a membrane"))

    def test_import_needs_own_course_and_sign_in(self):
        token = self.share().json()["token"]
        self.client.force_authenticate(self.friend)
        response = self.client.post(f"/api/shares/{token}/import/", {"course": str(self.course.id)}, format="json")
        self.assertEqual(response.status_code, 400)
        self.client.force_authenticate(None)
        response = self.client.post(f"/api/shares/{token}/import/", {"course": str(self.friend_course.id)}, format="json")
        self.assertIn(response.status_code, (401, 403))

    @override_settings(SHARE_IMPORT_MAX_ITEMS=2)
    def test_oversized_imports_are_refused(self):
        token = self.share(kind="deck").json()["token"]
        self.client.force_authenticate(self.friend)
        response = self.client.post(f"/api/shares/{token}/import/", {"course": str(self.friend_course.id)}, format="json")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["error"]["code"], "too_large")
