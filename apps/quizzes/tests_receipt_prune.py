"""Pruning old offline-review receipts (task, command, beat entry)."""
from __future__ import annotations

import datetime as dt
from io import StringIO

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.utils import timezone

from apps.quizzes import reviews, tasks
from apps.quizzes.models import ReviewReceipt

User = get_user_model()


@override_settings(REVIEW_RECEIPT_RETENTION_DAYS=30)
class PruneReviewReceiptsTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("pruner", "pruner@example.com", "pw-12345678")
        self.now = timezone.now()
        self.old = self.receipt("old-review-1", days=31)
        self.edge = self.receipt("edge-review-1", days=29)
        self.fresh = self.receipt("fresh-review", days=0)

    def receipt(self, client_id: str, days: int) -> ReviewReceipt:
        row = ReviewReceipt.objects.create(user=self.user, client_review_id=client_id, reviewed_at=self.now)
        ReviewReceipt.objects.filter(pk=row.pk).update(created_at=self.now - dt.timedelta(days=days))
        return row

    def remaining(self) -> set[str]:
        return set(ReviewReceipt.objects.values_list("client_review_id", flat=True))

    def test_deletes_receipts_older_than_the_retention(self):
        self.assertEqual(reviews.prune_review_receipts(now=self.now), 1)
        self.assertEqual(self.remaining(), {"edge-review-1", "fresh-review"})

    def test_dry_run_only_counts(self):
        self.assertEqual(reviews.prune_review_receipts(now=self.now, dry_run=True), 1)
        self.assertEqual(len(self.remaining()), 3)

    def test_retention_comes_from_the_setting(self):
        with override_settings(REVIEW_RECEIPT_RETENTION_DAYS=7):
            self.assertEqual(reviews.prune_review_receipts(now=self.now), 2)
        self.assertEqual(self.remaining(), {"fresh-review"})

    def test_retention_is_at_least_one_day(self):
        with override_settings(REVIEW_RECEIPT_RETENTION_DAYS=0):
            reviews.prune_review_receipts(now=self.now)
        self.assertIn("fresh-review", self.remaining())

    def test_deletes_in_batches(self):
        for n in range(5):
            self.receipt(f"batch-review-{n}", days=40)
        self.assertEqual(reviews.prune_review_receipts(now=self.now, batch_size=2), 6)
        self.assertEqual(self.remaining(), {"edge-review-1", "fresh-review"})

    def test_celery_task(self):
        self.assertEqual(tasks.prune_review_receipts.name, "quizzes.prune_review_receipts")
        self.assertEqual(tasks.prune_review_receipts(), 1)
        self.assertEqual(self.remaining(), {"edge-review-1", "fresh-review"})

    def test_command_dry_run_and_real_run(self):
        out = StringIO()
        call_command("prune_review_receipts", "--dry-run", stdout=out)
        self.assertIn("Would delete 1 review receipt", out.getvalue())
        self.assertEqual(len(self.remaining()), 3)
        out = StringIO()
        call_command("prune_review_receipts", stdout=out)
        self.assertIn("Deleted 1 review receipt", out.getvalue())
        self.assertEqual(self.remaining(), {"edge-review-1", "fresh-review"})

    def test_command_days_option(self):
        out = StringIO()
        call_command("prune_review_receipts", "--days", "7", stdout=out)
        self.assertIn("Deleted 2 review receipts", out.getvalue())


class PruneScheduleTests(TestCase):
    def test_daily_beat_entry_and_default_retention(self):
        entry = settings.CELERY_BEAT_SCHEDULE["quizzes-prune-review-receipts"]
        self.assertEqual(entry["task"], "quizzes.prune_review_receipts")
        schedule = entry["schedule"]
        self.assertEqual((len(schedule.hour), len(schedule.minute)), (1, 1))
        self.assertGreaterEqual(settings.REVIEW_RECEIPT_RETENTION_DAYS, 30)
