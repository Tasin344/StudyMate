"""Management command: portable JSON export of the database.

For real backups (SQL dump + uploads + media + vector store, checksums,
retention, restore) use ``backup_all`` / ``restore_all``; ``--format sql``
runs ``backup_all``.
"""
from __future__ import annotations

import os
from datetime import datetime

from django.conf import settings
from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = (
        "Export the database as a timestamped JSON fixture in backups/ (portable across "
        "database vendors). --format sql runs backup_all (the full backup)."
    )

    def add_arguments(self, parser):
        parser.add_argument("--dir", default="backups", help="Output directory.")
        parser.add_argument("--format", default="json", choices=["json", "sql"])

    def handle(self, *args, **options):
        out_dir = settings.BASE_DIR / options["dir"]
        out_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        if options["format"] == "json":
            from django.core.management import call_command

            path = out_dir / f"studymate-{stamp}.json"
            with open(path, "w", encoding="utf-8") as fh:
                call_command("dumpdata", stdout=fh, indent=2)
            self.stdout.write(self.style.SUCCESS(f"Wrote {path}"))
        else:
            from django.core.management import call_command

            call_command("backup_all", stdout=self.stdout, stderr=self.stderr)
