"""Create the notifications that are due now (what Celery beat runs).

    manage.py send_due_notifications                 # everything due now
    manage.py send_due_notifications --dry-run       # show, write nothing
    manage.py send_due_notifications --now 2026-11-15T18:30+06:00 --only weekly
    manage.py send_due_notifications --user ana      # one account only
"""

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db.models import Q
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from apps.notifications import jobs


class Command(BaseCommand):
    help = "Create due deadline reminders, review nudges and weekly digests, and deliver deferred email/push."

    def add_arguments(self, parser):
        parser.add_argument("--dry-run", action="store_true", help="Only list what would be created.")
        parser.add_argument(
            "--now",
            help="Evaluate at this ISO 8601 moment instead of the current time "
            "(a naive value is read in TIME_ZONE).",
        )
        parser.add_argument(
            "--only", action="append", choices=jobs.JOBS, help="Run only this job (repeatable)."
        )
        parser.add_argument("--user", help="Limit to one account (username or email).")
        parser.add_argument(
            "--no-deferred", action="store_true", help="Do not deliver email/push held back by quiet hours."
        )

    def handle(self, *args, **options):
        now = self._parse_now(options["now"])
        user_ids = None
        if options["user"]:
            value = options["user"].strip()
            user = get_user_model().objects.filter(Q(username=value) | Q(email__iexact=value)).first()
            if user is None:
                raise CommandError(f"No account named {value!r}.")
            user_ids = [user.pk]

        dry_run = options["dry_run"]
        result = jobs.run(
            now,
            jobs=options["only"] or jobs.JOBS,
            dry_run=dry_run,
            user_ids=user_ids,
            deferred=not dry_run and not options["no_deferred"],
        )
        verb = "would create" if dry_run else "due"
        for p in result.planned:
            self.stdout.write(f"{verb}: {p.user.username} [{p.kind}] {p.dedupe_key} - {p.title}")
        if dry_run:
            self.stdout.write(self.style.SUCCESS(f"Dry run at {now.isoformat()}: {len(result.planned)} notification(s) due."))
        else:
            self.stdout.write(self.style.SUCCESS(
                f"At {now.isoformat()}: created {result.created} notification(s); "
                f"{result.deferred} deferred delivery(ies) processed."
            ))

    @staticmethod
    def _parse_now(value):
        if not value:
            return timezone.now()
        try:
            parsed = parse_datetime(value)
        except ValueError:
            parsed = None
        if parsed is None:
            raise CommandError(f"--now must be an ISO 8601 date and time, got {value!r}.")
        if timezone.is_naive(parsed):
            parsed = timezone.make_aware(parsed, timezone.get_default_timezone())
        return parsed
