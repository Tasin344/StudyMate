"""Management command: write a full backup archive and apply the retention policy."""

from __future__ import annotations

import logging
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from apps.core.backup import BackupError, create_backup, prune_backups

logger = logging.getLogger("studymate.backup")


class Command(BaseCommand):
    help = (
        "Back up the database (mariadb-dump/mysqldump --single-transaction, or the SQLite "
        "file), private uploads, media and the Chroma store into one timestamped .tar.gz "
        "with a manifest (sha256, sizes, release, migrations, row counts), then prune old "
        "archives (BACKUP_KEEP_DAILY / BACKUP_KEEP_WEEKLY)."
    )

    def add_arguments(self, parser):
        parser.add_argument("--output-dir", help="Directory for the archive (default: BACKUP_DIR).")
        parser.add_argument("--keep-daily", type=int, help="Days to keep (default: BACKUP_KEEP_DAILY).")
        parser.add_argument("--keep-weekly", type=int, help="Weeks to keep (default: BACKUP_KEEP_WEEKLY).")
        parser.add_argument("--no-prune", action="store_true", help="Do not delete old archives.")

    def handle(self, *args, **options):
        # Failures of a scheduled backup must reach the error tracker.
        from studymate.sentry import setup_sentry

        setup_sentry()
        output_dir = Path(options["output_dir"] or settings.BACKUP_DIR)
        try:
            result = create_backup(output_dir)
            if not options["no_prune"]:
                keep_daily = options["keep_daily"] if options["keep_daily"] is not None else settings.BACKUP_KEEP_DAILY
                keep_weekly = options["keep_weekly"] if options["keep_weekly"] is not None else settings.BACKUP_KEEP_WEEKLY
                result.pruned = prune_backups(output_dir, keep_daily, keep_weekly)
        except BackupError as exc:
            logger.error("Backup failed: %s", exc)
            raise CommandError(str(exc)) from exc
        except Exception:
            logger.exception("Backup failed")
            raise

        manifest = result.manifest
        rows = sum(manifest["database"]["tables"].values())
        self.stdout.write(self.style.SUCCESS(f"Backup written: {result.path}"))
        self.stdout.write(
            f"  size {result.path.stat().st_size} bytes; database {manifest['database']['vendor']} "
            f"({len(manifest['database']['tables'])} tables, {rows} rows, {manifest['database']['tool']})"
        )
        for name, meta in manifest["components"].items():
            self.stdout.write(f"  {name}: {meta['files']} files, {meta['bytes']} bytes")
        for path in result.pruned:
            self.stdout.write(f"  pruned {path.name}")
