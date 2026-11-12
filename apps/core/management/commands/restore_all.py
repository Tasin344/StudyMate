"""Management command: restore a ``backup_all`` archive into a target database and directory."""

from __future__ import annotations

import logging
import tempfile
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from apps.core.backup import (
    BackupError,
    DbConfig,
    check_files_target,
    compare_counts,
    count_rows_in,
    drop_database,
    extract_verified,
    latest_backup,
    restore_database,
    restore_files,
    unknown_migrations,
)

logger = logging.getLogger("studymate.backup")


class Command(BaseCommand):
    help = (
        "Restore a backup_all archive. Every file is checked against the manifest "
        "(sha256) before anything is touched. The database dump goes into --target-db "
        "(created if missing; the configured database and non-empty targets are refused "
        "without --force) and uploads/media/chroma into --files-dir. --verify compares "
        "row and file counts with the manifest; --drop-after removes the target database "
        "afterwards (restore drills)."
    )

    def add_arguments(self, parser):
        parser.add_argument("archive", nargs="?", help="Path to a studymate-*.tar.gz archive.")
        parser.add_argument("--latest", action="store_true",
                            help="Use the newest archive in --backup-dir (default: BACKUP_DIR).")
        parser.add_argument("--backup-dir", help="Where --latest looks (default: BACKUP_DIR).")
        parser.add_argument("--target-db",
                            help="MySQL database name to restore into (SQLite: a file path).")
        parser.add_argument("--files-dir",
                            help="Directory that receives private_uploads/, media/ and chroma_data/; "
                                 "existing ones are renamed to <name>.pre-restore-<stamp>.")
        parser.add_argument("--no-db", action="store_true", help="Skip the database.")
        parser.add_argument("--no-files", action="store_true", help="Skip uploads, media and Chroma.")
        parser.add_argument("--force", action="store_true",
                            help="Allow the configured database or a target that already has tables.")
        parser.add_argument("--verify", action="store_true",
                            help="Fail unless restored row/file counts match the manifest.")
        parser.add_argument("--drop-after", action="store_true",
                            help="Drop the target database at the end (restore drill).")

    def handle(self, *args, **options):
        archive = self._archive(options)
        want_db, want_files = not options["no_db"], not options["no_files"]
        target, files_dir = options["target_db"], options["files_dir"]
        if not (want_db or want_files):
            raise CommandError("Nothing to restore: --no-db and --no-files were both given.")
        if want_db and not target:
            raise CommandError("Pass --target-db NAME (or --no-db).")
        if want_files and not files_dir:
            raise CommandError("Pass --files-dir DIR (or --no-files).")

        cfg = DbConfig.from_settings()
        problems: list[str] = []
        restored_db = False
        try:
            if want_files:
                check_files_target(Path(files_dir))  # before the database is touched
            with tempfile.TemporaryDirectory(prefix="studymate-restore-") as tmp:
                staging = Path(tmp)
                manifest = extract_verified(archive, staging)
                self.stdout.write(
                    f"Archive {archive.name}: created {manifest['created_at']}, "
                    f"release {manifest['app'].get('release') or 'unknown'}, "
                    f"{len(manifest['files'])} files verified (sha256)."
                )
                newer = unknown_migrations(manifest)
                if newer:
                    self.stdout.write(self.style.WARNING(
                        "The backup has migrations this code does not know (taken by a newer "
                        "release?): " + ", ".join(newer[:10])
                    ))
                if want_db:
                    if target == cfg.name and options["force"]:
                        self.stdout.write(self.style.WARNING(
                            f"Overwriting the configured database {target!r}: stop web/worker/beat first."
                        ))
                    restore_database(cfg, manifest, staging, target, force=options["force"])
                    restored_db = True
                    self.stdout.write(self.style.SUCCESS(f"Database restored into {target}."))
                    if options["verify"]:
                        problems += self._verify_rows(cfg, target, manifest)
                if want_files:
                    counts = restore_files(staging, Path(files_dir))
                    self.stdout.write(self.style.SUCCESS(f"Files restored into {files_dir}:"))
                    for component, found in counts.items():
                        expected = manifest["components"].get(component, {}).get("files", 0)
                        self.stdout.write(f"  {component}: {found} files (expected {expected})")
                        if options["verify"] and found != expected:
                            problems.append(f"{component}: {found} files, expected {expected}")
        except BackupError as exc:
            logger.error("Restore failed: %s", exc)
            raise CommandError(str(exc)) from exc
        finally:
            if restored_db and options["drop_after"]:
                drop_database(cfg, target)
                self.stdout.write(f"Dropped database {target}.")

        if problems:
            raise CommandError("Verification failed: " + "; ".join(problems[:20]))
        if options["verify"]:
            self.stdout.write(self.style.SUCCESS("Verification passed."))

    def _archive(self, options) -> Path:
        if options["latest"]:
            directory = Path(options["backup_dir"] or settings.BACKUP_DIR)
            archive = latest_backup(directory)
            if archive is None:
                raise CommandError(f"No studymate-*.tar.gz archive in {directory}.")
            return archive
        if not options["archive"]:
            raise CommandError("Pass the archive path or --latest.")
        archive = Path(options["archive"])
        if not archive.is_file():
            raise CommandError(f"{archive} does not exist.")
        return archive

    def _verify_rows(self, cfg: DbConfig, target: str, manifest: dict) -> list[str]:
        expected = manifest["database"]["tables"]
        actual = count_rows_in(cfg, target, list(expected))
        problems = compare_counts(expected, actual)
        if not problems:
            self.stdout.write(self.style.SUCCESS(
                f"Row counts match for all {len(expected)} tables ({sum(expected.values())} rows)."
            ))
        return problems
