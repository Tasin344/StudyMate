"""Delete old offline-review receipts (what Celery beat runs daily).

    manage.py prune_review_receipts              # keep REVIEW_RECEIPT_RETENTION_DAYS
    manage.py prune_review_receipts --dry-run    # only count
    manage.py prune_review_receipts --days 60    # other retention
"""

from django.conf import settings
from django.core.management.base import BaseCommand

from apps.quizzes import reviews


class Command(BaseCommand):
    help = "Delete flashcard review receipts (offline replay ids) older than the retention period."

    def add_arguments(self, parser):
        parser.add_argument("--dry-run", action="store_true", help="Only count what would be deleted.")
        parser.add_argument(
            "--days",
            type=int,
            help="Keep receipts this many days (default: REVIEW_RECEIPT_RETENTION_DAYS; at least 1).",
        )

    def handle(self, *args, **options):
        days = options["days"] if options["days"] is not None else settings.REVIEW_RECEIPT_RETENTION_DAYS
        count = reviews.prune_review_receipts(days=days, dry_run=options["dry_run"])
        noun = "review receipt" if count == 1 else "review receipts"
        if options["dry_run"]:
            self.stdout.write(f"Would delete {count} {noun} older than {max(1, days)} days.")
        else:
            self.stdout.write(self.style.SUCCESS(f"Deleted {count} {noun} older than {max(1, days)} days."))
