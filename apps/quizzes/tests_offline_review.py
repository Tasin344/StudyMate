"""Offline flashcard review: client review ids make replayed reviews idempotent."""

from __future__ import annotations

from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from apps.core.models import UsageEvent
from apps.courses.models import Course
from apps.quizzes.models import Flashcard, FlashcardDeck, ReviewReceipt

User = get_user_model()


class OfflineReviewTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.user = User.objects.create_user("ana", "ana@example.com", "pw-12345678")
        self.other = User.objects.create_user("ben", "ben@example.com", "pw-12345678")
        course = Course.objects.create(owner=self.user, code="BIO1", title="Biology")
        self.deck = FlashcardDeck.objects.create(user=self.user, course=course, title="Cells")
        past = timezone.now() - timedelta(days=1)
        self.card = Flashcard.objects.create(deck=self.deck, user=self.user, front="ATP?", back="Energy", next_review_at=past)
        self.card2 = Flashcard.objects.create(deck=self.deck, user=self.user, front="DNA?", back="Genes", next_review_at=past)
        other_course = Course.objects.create(owner=self.other, code="X1", title="Other")
        other_deck = FlashcardDeck.objects.create(user=self.other, course=other_course, title="Theirs")
        self.foreign = Flashcard.objects.create(deck=other_deck, user=self.other, front="?", back="!", next_review_at=past)
        self.client.force_authenticate(self.user)

    def review(self, **body):
        return self.client.post(f"/api/decks/{self.deck.id}/review/", body, format="json")

    def reviewed_events(self):
        return UsageEvent.objects.filter(user=self.user, event_type=UsageEvent.EventType.FLASHCARD_REVIEWED).count()

    def test_duplicate_client_review_id_is_applied_once(self):
        first = self.review(card=str(self.card.id), quality=4, client_review_id="rev-0001-abcdef")
        self.assertEqual(first.status_code, 200, first.content)
        self.assertFalse(first.json()["duplicate"])
        self.card.refresh_from_db()
        state = (self.card.repetitions, self.card.next_review_at, self.card.interval_days)
        self.assertEqual(self.card.repetitions, 1)

        again = self.review(card=str(self.card.id), quality=4, client_review_id="rev-0001-abcdef")
        self.assertEqual(again.status_code, 200)
        self.assertTrue(again.json()["duplicate"])
        self.card.refresh_from_db()
        self.assertEqual((self.card.repetitions, self.card.next_review_at, self.card.interval_days), state)
        self.assertEqual(ReviewReceipt.objects.filter(user=self.user).count(), 1)
        self.assertEqual(self.reviewed_events(), 1)

    def test_review_without_client_id_still_works(self):
        response = self.review(card=str(self.card.id), quality=5)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["repetitions"], 1)
        self.assertEqual(ReviewReceipt.objects.count(), 0)

    def test_client_ids_are_scoped_per_user(self):
        ReviewReceipt.objects.create(user=self.other, client_review_id="shared-id-123", reviewed_at=timezone.now())
        response = self.review(card=str(self.card.id), quality=4, client_review_id="shared-id-123")
        self.assertFalse(response.json()["duplicate"])

    def test_malformed_client_id_is_rejected(self):
        response = self.review(card=str(self.card.id), quality=4, client_review_id="bad id <script>")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.review(card=str(self.card.id), quality=4, client_review_id="x" * 65).status_code, 400)

    def test_offline_review_time_is_used_and_clamped(self):
        reviewed_at = timezone.now() - timedelta(hours=6)
        self.review(card=str(self.card.id), quality=4, client_review_id="rev-time-0001", reviewed_at=reviewed_at.isoformat())
        self.card.refresh_from_db()
        self.assertLess(abs((self.card.last_reviewed_at - reviewed_at).total_seconds()), 2)
        future = timezone.now() + timedelta(days=3)
        self.review(card=str(self.card2.id), quality=4, client_review_id="rev-time-0002", reviewed_at=future.isoformat())
        self.card2.refresh_from_db()
        self.assertLessEqual(self.card2.last_reviewed_at, timezone.now())

    def test_sync_applies_queue_and_reports_each_review(self):
        stamp = (timezone.now() - timedelta(minutes=30)).isoformat()
        ReviewReceipt.objects.create(user=self.user, client_review_id="already-synced-1", card=self.card2, reviewed_at=timezone.now())
        payload = {
            "reviews": [
                {"client_review_id": "queued-0000001", "card": str(self.card.id), "quality": 1, "reviewed_at": stamp},
                {"client_review_id": "already-synced-1", "card": str(self.card2.id), "quality": 5, "reviewed_at": stamp},
                {"client_review_id": "queued-0000002", "card": str(self.foreign.id), "quality": 4, "reviewed_at": stamp},
                {"client_review_id": "queued-0000003", "card": "not-a-uuid", "quality": 4},
            ]
        }
        response = self.client.post("/api/decks/sync-reviews/", payload, format="json")
        self.assertEqual(response.status_code, 200, response.content)
        body = response.json()
        statuses = {r["client_review_id"]: r["status"] for r in body["results"]}
        self.assertEqual(
            statuses,
            {
                "queued-0000001": "applied",
                "already-synced-1": "duplicate",
                "queued-0000002": "not_found",
                "queued-0000003": "invalid",
            },
        )
        self.assertEqual((body["applied"], body["duplicates"]), (1, 1))
        self.card.refresh_from_db()
        self.assertEqual(self.card.lapses, 1)
        self.card2.refresh_from_db()
        self.assertEqual(self.card2.repetitions, 0)  # duplicate: not rescheduled
        self.foreign.refresh_from_db()
        self.assertEqual(self.foreign.repetitions, 0)
        # Replaying the whole queue changes nothing.
        replay = self.client.post("/api/decks/sync-reviews/", payload, format="json").json()
        self.assertEqual(replay["applied"], 0)
        self.assertEqual(self.reviewed_events(), 1)

    @override_settings(OFFLINE_REVIEW_SYNC_MAX=2)
    def test_sync_rejects_oversized_batches(self):
        reviews = [{"client_review_id": f"queued-{i:08d}", "card": str(self.card.id), "quality": 4} for i in range(3)]
        response = self.client.post("/api/decks/sync-reviews/", {"reviews": reviews}, format="json")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.client.post("/api/decks/sync-reviews/", {"reviews": "x"}, format="json").status_code, 400)

    def test_sync_requires_sign_in(self):
        self.client.force_authenticate(None)
        response = self.client.post("/api/decks/sync-reviews/", {"reviews": []}, format="json")
        self.assertIn(response.status_code, (401, 403))
