"""Management command: back up the database to a timestamped file."""
from __future__ import annotations

import os
from datetime import datetime

from django.conf import settings
from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = "Dump the database to a timestamped SQL/JSON file in backups/."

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
            self.stdout.write(self.style.WARNING("SQL dump: use mysqldump/pg_dump directly."))
