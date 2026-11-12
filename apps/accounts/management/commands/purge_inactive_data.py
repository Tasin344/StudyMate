"""Apply the data-retention policy (dry run unless ``--apply`` is given).

Run it daily, e.g. from cron::

    python manage.py purge_inactive_data --apply

See ``apps/accounts/retention.py`` for the policy and the settings
``RETENTION_UNVERIFIED_DAYS``, ``RETENTION_INACTIVE_DAYS``,
``RETENTION_WARNING_DAYS`` and ``RETENTION_CHAT_DAYS``.
"""

from __future__ import annotations

from django.core.management.base import BaseCommand

from apps.accounts.retention import RetentionPolicy, run_retention


class Command(BaseCommand):
    help = (
        "Delete never-verified and long-inactive accounts, warn inactive "
        "accounts before deletion and purge old tutor chats. Dry run by default."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--apply",
            action="store_true",
            help="Actually delete and send warnings. Without it nothing is changed.",
        )

    def handle(self, *args, **options):
        apply = options["apply"]
        policy = RetentionPolicy.from_settings()
        report = run_retention(apply=apply, policy=policy)
        verbose = options["verbosity"] >= 2
        verb = "Deleted" if apply else "Would delete"

        def line(label, names):
            self.stdout.write(f"  {label}: {len(names)}")
            if verbose and names:
                self.stdout.write("    " + ", ".join(names))

        mode = "APPLY" if apply else "DRY RUN - nothing was changed; pass --apply to act"
        self.stdout.write(f"Data retention ({mode})")
        line(
            f"{verb} never-verified accounts unused for {policy.unverified_days} days",
            report.unverified_deleted,
        )
        line(
            f"{'Warned' if apply else 'Would warn'} accounts inactive for "
            f"{max(policy.inactive_days - policy.warning_days, 1)} days",
            report.inactive_warned,
        )
        if report.warning_failed:
            line("Warnings that could not be sent (retried next run)", report.warning_failed)
        line(
            f"{verb} accounts inactive for {policy.inactive_days} days (warned "
            f"{policy.warning_days}+ days ago)",
            report.inactive_deleted,
        )
        if policy.chat_days:
            self.stdout.write(
                f"  {verb} chat messages older than {policy.chat_days} days: "
                f"{report.chat_messages_deleted} (and {report.chat_sessions_deleted} empty chats)"
            )
        else:
            self.stdout.write("  Chat purge: off (RETENTION_CHAT_DAYS=0)")
        self.stdout.write(self.style.SUCCESS("Done." if apply else "Dry run complete."))
