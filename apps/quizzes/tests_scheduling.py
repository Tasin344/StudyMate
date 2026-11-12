"""SM-2: the one flashcard scheduler (pure policy and the model adapter)."""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path

from django.contrib.auth import get_user_model
from django.test import SimpleTestCase, TestCase
from django.utils import timezone

from apps.courses.models import Course
from apps.quizzes.models import Flashcard, FlashcardDeck
from apps.quizzes.scheduling import MIN_EASE, SM2State, quality_for, sm2


class SM2PolicyTests(SimpleTestCase):
    def test_intervals_grow_1_6_then_by_ease(self):
        state = SM2State()
        intervals = []
        for _ in range(4):
            state = sm2(state, 4)
            intervals.append(state.interval_days)
        self.assertEqual(intervals, [1, 6, 15, 38])
        self.assertEqual(state.repetitions, 4)

    def test_a_lapse_starts_over_and_lowers_ease(self):
        state = sm2(sm2(SM2State(), 5), 5)
        failed = sm2(state, 1)
        self.assertEqual((failed.repetitions, failed.interval_days, failed.lapses), (0, 1, 1))
        self.assertLess(failed.ease_factor, state.ease_factor)

    def test_ease_never_drops_below_the_floor(self):
        state = SM2State()
        for _ in range(10):
            state = sm2(state, 0)
        self.assertEqual(state.ease_factor, MIN_EASE)

    def test_inputs_map_to_quality(self):
        self.assertEqual(quality_for(quality=2), 2)
        self.assertEqual([quality_for(rating=r) for r in ("again", "hard", "good", "easy")], [1, 3, 4, 5])
        self.assertEqual((quality_for(was_correct=True), quality_for(was_correct=False)), (4, 1))
        with self.assertRaises(ValueError):
            quality_for(quality=6)

    def test_old_scheduler_modules_are_gone(self):
        package = Path(__file__).resolve().parent
        for name in ("sm2.py", "sm2_scheduler.py", "spaced_repetition.py"):
            self.assertFalse((package / name).exists(), name)


class FlashcardScheduleTests(TestCase):
    def setUp(self):
        user = get_user_model().objects.create_user("sam", "sam@example.com", "pw-12345678")
        course = Course.objects.create(owner=user, code="C1", title="Course")
        deck = FlashcardDeck.objects.create(user=user, course=course, title="Deck")
        self.card = Flashcard.objects.create(deck=deck, user=user, front="Q", back="A")

    def test_every_input_style_uses_sm2(self):
        now = timezone.now()
        self.card.schedule(rating="good", now=now)
        self.card.refresh_from_db()
        self.assertEqual((self.card.repetitions, self.card.interval_days), (1, 1))
        self.assertEqual(self.card.next_review_at, now + timedelta(days=1))
        self.card.schedule(True)
        self.card.refresh_from_db()
        self.assertEqual(self.card.interval_days, 6)
        self.card.schedule_sm2(1)
        self.card.refresh_from_db()
        self.assertEqual((self.card.repetitions, self.card.interval_days, self.card.lapses), (0, 1, 1))

    def test_an_unsaved_card_is_scheduled_in_memory(self):
        card = Flashcard(deck=self.card.deck, user=self.card.user, front="Q2", back="A2")
        card.schedule(quality=5)
        self.assertEqual(card.repetitions, 1)
        self.assertFalse(Flashcard.objects.filter(front="Q2").exists())
