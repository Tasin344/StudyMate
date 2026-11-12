"""Backup / restore: archive layout, credentials handling, retention, restore guards.

The MySQL client binaries are replaced by :class:`FakeMysql` (a stand-in for
``subprocess.run``), so these tests run the same on SQLite and MySQL and
never touch a real server.  The real end-to-end drill (dump of the dev data,
restore into ``test_restore_check``, row-count comparison) is documented in
``docs/operations/backup-restore.md``.
"""

from __future__ import annotations

import io
import os
import shutil
import stat
import subprocess
import tarfile
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import SimpleTestCase, TestCase, override_settings

from apps.core import backup
from apps.core.backup import (
    BackupError,
    DbConfig,
    create_backup,
    extract_verified,
    mysql_defaults_file,
    prune_backups,
    read_manifest,
    restore_database,
    restore_files,
    select_to_keep,
)

PASSWORD = 'pa"ss\\word-123'
FAKE_DUMP = b"-- fake dump\nCREATE TABLE `t` (`id` int);\nINSERT INTO `t` VALUES (1);\n"
REPO_ROOT = Path(__file__).resolve().parents[2]


def mysql_cfg(name: str = "studymate") -> DbConfig:
    return DbConfig(vendor="mysql", name=name, user="app", password=PASSWORD, host="127.0.0.1", port="3307")


class FakeMysql:
    """Records every client/dump invocation instead of running it."""

    def __init__(self, existing_tables: str = "0", counts: dict | None = None, fail_on: str = ""):
        self.calls: list[dict] = []
        self.existing_tables = existing_tables
        self.counts = counts or {}
        self.fail_on = fail_on
        self.loaded = b""

    def __call__(self, cmd, stdout=None, stderr=None, stdin=None, **kwargs):
        cnf = next((a.split("=", 1)[1] for a in cmd if a.startswith("--defaults-extra-file=")), "")
        self.calls.append({
            "argv": list(cmd),
            "cnf": Path(cnf).read_text() if cnf else "",
            "mode": stat.S_IMODE(os.stat(cnf).st_mode) if cnf else None,
        })
        if self.fail_on and self.fail_on in " ".join(cmd):
            return subprocess.CompletedProcess(cmd, 2, stdout=b"", stderr=b"ERROR 1045: Access denied")
        out = b""
        if "dump" in Path(cmd[0]).name:
            stdout.write(FAKE_DUMP)
        elif stdin is not None:
            self.loaded = stdin.read()
        elif "-e" in cmd:
            sql = cmd[cmd.index("-e") + 1]
            if "information_schema" in sql:
                out = f"{self.existing_tables}\n".encode()
            elif sql.startswith("SELECT '"):
                out = "".join(f"{t}\t{n}\n" for t, n in self.counts.items()).encode()
        return subprocess.CompletedProcess(cmd, 0, stdout=out if stdout is subprocess.PIPE else None, stderr=b"")

    def sql(self) -> list[str]:
        return [c["argv"][c["argv"].index("-e") + 1] for c in self.calls if "-e" in c["argv"]]


class BackupTestMixin:
    """Temp uploads/media/chroma/backup dirs and a fake MySQL server."""

    def setUp(self):
        super().setUp()
        self.tmp = Path(tempfile.mkdtemp(prefix="sm-backup-test-"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        roots = {name: self.tmp / name for name in ("uploads", "media", "chroma", "backups")}
        (roots["uploads"] / "documents" / "1").mkdir(parents=True)
        (roots["uploads"] / "documents" / "1" / "notes.pdf").write_bytes(b"%PDF-1.4 fake")
        (roots["media"] / "avatars").mkdir(parents=True)
        (roots["media"] / "avatars" / "a.png").write_bytes(b"\x89PNG fake")
        roots["chroma"].mkdir()
        (roots["chroma"] / "chroma.sqlite3").write_bytes(b"SQLite format 3\x00 fake")
        (roots["chroma"] / ".studymate.chroma.lock").write_text("")
        self.roots = roots
        overrides = override_settings(
            PRIVATE_UPLOAD_ROOT=roots["uploads"],
            MEDIA_ROOT=roots["media"],
            CHROMA_DIR=roots["chroma"],
            BACKUP_DIR=roots["backups"],
            BACKUP_MYSQLDUMP="mariadb-dump",
            BACKUP_MYSQL_CLIENT="mariadb",
            BACKUP_KEEP_DAILY=7,
            BACKUP_KEEP_WEEKLY=4,
        )
        overrides.enable()
        self.addCleanup(overrides.disable)
        self.fake = FakeMysql()
        for patcher in (
            mock.patch.object(backup.subprocess, "run", self.fake),
            mock.patch.object(backup.DbConfig, "from_settings", classmethod(lambda cls, alias="default": mysql_cfg())),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    def make_backup(self, now: datetime | None = None):
        return create_backup(self.roots["backups"], now=now)


class DefaultsFileTests(SimpleTestCase):
    def test_credentials_go_to_a_private_temp_file_that_is_removed(self):
        with mysql_defaults_file(mysql_cfg()) as path:
            self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)
            content = Path(path).read_text()
        self.assertFalse(os.path.exists(path))
        self.assertIn("[client]", content)
        self.assertIn('password="pa\\"ss\\\\word-123"', content)
        self.assertIn("port=3307", content)

    def test_unsafe_identifiers_are_refused(self):
        for name in ("studymate; DROP DATABASE x", "a`b", "", "x" * 65):
            with self.subTest(name=name), self.assertRaises(BackupError):
                backup.check_identifier(name)


class CreateBackupTests(BackupTestMixin, TestCase):
    def test_dump_uses_consistent_flags_and_never_puts_the_password_on_the_command_line(self):
        self.make_backup()
        dump_calls = [c for c in self.fake.calls if "dump" in c["argv"][0]]
        self.assertEqual(len(dump_calls), 1)
        argv = dump_calls[0]["argv"]
        for flag in ("--single-transaction", "--routines", "--triggers"):
            self.assertIn(flag, argv)
        self.assertEqual(argv[-1], "studymate")
        self.assertTrue(argv[1].startswith("--defaults-extra-file="))
        self.assertFalse(any(PASSWORD in arg or "pa\"ss" in arg for arg in argv))
        self.assertIn("password=", dump_calls[0]["cnf"])
        self.assertEqual(dump_calls[0]["mode"], 0o600)

    def test_archive_holds_dump_files_and_a_manifest_with_checksums(self):
        result = self.make_backup(now=datetime(2026, 11, 12, 3, 4, 5, tzinfo=timezone.utc))
        self.assertEqual(result.path.name, "studymate-20261112-030405.tar.gz")
        self.assertEqual(stat.S_IMODE(result.path.stat().st_mode), 0o600)
        self.assertFalse(list(self.roots["backups"].glob("*.partial")))
        with tarfile.open(result.path) as tar:
            names = set(tar.getnames())
            dump = tar.extractfile("database/studymate.sql").read()
        self.assertEqual(dump, FAKE_DUMP)
        self.assertLessEqual(
            {"manifest.json", "database/studymate.sql", "uploads/documents/1/notes.pdf",
             "media/avatars/a.png", "chroma/chroma.sqlite3"},
            names,
        )
        self.assertNotIn("chroma/.studymate.chroma.lock", names)

        manifest = read_manifest(result.path)
        self.assertEqual(manifest, result.manifest)
        self.assertEqual(manifest["database"]["vendor"], "mysql")
        self.assertEqual(manifest["database"]["tool"], "mariadb-dump")
        self.assertIn("accounts_user", manifest["database"]["tables"])
        self.assertIn("0001_initial", manifest["database"]["migrations"]["documents"])
        self.assertEqual(manifest["components"]["uploads"]["files"], 1)
        self.assertEqual(manifest["components"]["chroma"]["files"], 1)
        meta = manifest["files"]["media/avatars/a.png"]
        self.assertEqual(meta["size"], len(b"\x89PNG fake"))
        self.assertEqual(meta["sha256"], backup.sha256_file(self.roots["media"] / "avatars" / "a.png"))
        self.assertIn("release", manifest["app"])

    def test_failed_dump_raises_and_leaves_no_archive(self):
        self.fake.fail_on = "mariadb-dump"
        with self.assertRaisesRegex(BackupError, "Access denied"):
            self.make_backup()
        self.assertEqual(list(self.roots["backups"].iterdir()), [])

    def test_backup_all_command_reports_and_applies_retention(self):
        self.roots["backups"].mkdir()
        old = self.roots["backups"] / "studymate-20200101-000000.tar.gz"
        old.write_bytes(b"old")
        unrelated = self.roots["backups"] / "studymate-20200101-000000.json"
        unrelated.write_text("{}")
        out = io.StringIO()
        call_command("backup_all", "--keep-daily", "1", "--keep-weekly", "0", stdout=out)
        text = out.getvalue()
        self.assertIn("Backup written:", text)
        self.assertIn("uploads: 1 files", text)
        self.assertIn("pruned studymate-20200101-000000.tar.gz", text)
        self.assertFalse(old.exists())
        self.assertTrue(unrelated.exists())

    def test_backup_all_turns_backup_errors_into_command_errors(self):
        self.fake.fail_on = "mariadb-dump"
        with self.assertRaisesRegex(CommandError, "mariadb-dump failed"):
            call_command("backup_all", "--no-prune", stdout=io.StringIO())


class VerifyArchiveTests(BackupTestMixin, TestCase):
    def test_extract_verified_accepts_an_intact_archive(self):
        result = self.make_backup()
        staging = self.tmp / "staging"
        manifest = extract_verified(result.path, staging)
        self.assertEqual((staging / "database" / "studymate.sql").read_bytes(), FAKE_DUMP)
        self.assertEqual(manifest["database"]["dump"], "database/studymate.sql")

    def test_tampered_archive_is_rejected_before_anything_is_restored(self):
        result = self.make_backup()
        tampered = self.tmp / "studymate-20261112-000000.tar.gz"
        with tarfile.open(result.path) as src, tarfile.open(tampered, "w:gz") as dst:
            for member in src.getmembers():
                data = src.extractfile(member).read()
                if member.name == "uploads/documents/1/notes.pdf":
                    data = b"%PDF-1.4 evil"
                member.size = len(data)
                dst.addfile(member, io.BytesIO(data))
        with self.assertRaisesRegex(BackupError, "checksum mismatch uploads/documents/1/notes.pdf"):
            extract_verified(tampered, self.tmp / "staging")

    def test_archive_without_manifest_is_rejected(self):
        bogus = self.tmp / "bogus.tar.gz"
        with tarfile.open(bogus, "w:gz") as tar:
            info = tarfile.TarInfo("hello.txt")
            tar.addfile(info, io.BytesIO(b""))
        with self.assertRaisesRegex(BackupError, "no manifest.json"):
            read_manifest(bogus)


class RetentionTests(SimpleTestCase):
    def test_keeps_newest_per_day_and_per_iso_week(self):
        start = datetime(2026, 9, 1, 2, 0, tzinfo=timezone.utc)
        stamps = []
        for day in range(60):  # two backups a day for 60 days
            stamps.append(start + timedelta(days=day))
            stamps.append(start + timedelta(days=day, hours=12))
        keep = select_to_keep(stamps, keep_daily=7, keep_weekly=4)
        newest = max(stamps)
        daily = {s for s in keep if newest - s < timedelta(days=7)}
        self.assertEqual(len(daily), 7)
        self.assertTrue(all(s.hour == 14 for s in daily))  # the newer one of each day
        weeks = {s.isocalendar()[:2] for s in keep}
        self.assertEqual(len(weeks), 4)
        self.assertLessEqual(len(keep), 7 + 4)
        self.assertIn(newest, keep)

    def test_zero_weekly_keeps_only_dailies(self):
        start = datetime(2026, 1, 1, tzinfo=timezone.utc)
        stamps = [start + timedelta(days=d) for d in range(20)]
        self.assertEqual(len(select_to_keep(stamps, keep_daily=3, keep_weekly=0)), 3)

    def test_prune_only_touches_studymate_archives(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            start = datetime(2026, 10, 1, 3, 0, tzinfo=timezone.utc)
            for day in range(10):
                stamp = (start + timedelta(days=day)).strftime(backup.STAMP_FORMAT)
                (directory / f"studymate-{stamp}.tar.gz").write_bytes(b"x")
            for name in ("notes.txt", "studymate-20200101-000000.json", "studymate-latest.tar.gz"):
                (directory / name).write_text("keep me")
            removed = prune_backups(directory, keep_daily=3, keep_weekly=0)
            self.assertEqual(len(removed), 7)
            left = sorted(p.name for p in directory.iterdir())
            self.assertIn("notes.txt", left)
            self.assertIn("studymate-latest.tar.gz", left)
            self.assertIn("studymate-20261010-030000.tar.gz", left)
            self.assertEqual(len(left), 6)


class RestoreTests(BackupTestMixin, TestCase):
    def staged(self):
        result = self.make_backup()
        staging = self.tmp / "staging"
        return result, extract_verified(result.path, staging), staging

    def test_refuses_the_configured_database_without_force(self):
        _, manifest, staging = self.staged()
        calls_before = len(self.fake.calls)
        with self.assertRaisesRegex(BackupError, "configured database"):
            restore_database(mysql_cfg(), manifest, staging, "studymate", force=False)
        self.assertEqual(len(self.fake.calls), calls_before)

    def test_refuses_a_non_empty_target_without_force(self):
        _, manifest, staging = self.staged()
        self.fake.existing_tables = "12"
        with self.assertRaisesRegex(BackupError, "already has 12 tables"):
            restore_database(mysql_cfg(), manifest, staging, "test_restore_check", force=False)
        self.assertFalse(any(s.startswith("CREATE DATABASE") for s in self.fake.sql()))

    def test_refuses_unsafe_target_names(self):
        _, manifest, staging = self.staged()
        with self.assertRaises(BackupError):
            restore_database(mysql_cfg(), manifest, staging, "x`; DROP DATABASE studymate; --", force=True)

    def test_loads_the_dump_into_a_new_utf8mb4_database(self):
        _, manifest, staging = self.staged()
        restore_database(mysql_cfg(), manifest, staging, "test_restore_check", force=False)
        self.assertIn(
            "CREATE DATABASE IF NOT EXISTS `test_restore_check` CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci",
            self.fake.sql(),
        )
        self.assertEqual(self.fake.loaded, FAKE_DUMP)
        self.assertEqual(self.fake.calls[-1]["argv"][-1], "test_restore_check")
        self.assertFalse(any(PASSWORD in a for c in self.fake.calls for a in c["argv"]))

    def test_vendor_mismatch_is_refused(self):
        _, manifest, staging = self.staged()
        with self.assertRaisesRegex(BackupError, "mysql dump"):
            restore_database(DbConfig(vendor="sqlite", name="/tmp/x.sqlite3"), manifest, staging, "/tmp/y", force=True)

    def test_restore_files_keeps_existing_directories_aside(self):
        _, manifest, staging = self.staged()
        target = self.tmp / "restored"
        (target / "media").mkdir(parents=True)
        (target / "media" / "old.txt").write_text("old")
        counts = restore_files(staging, target)
        self.assertEqual(counts, {"uploads": 1, "media": 1, "chroma": 1})
        self.assertTrue((target / "private_uploads" / "documents" / "1" / "notes.pdf").is_file())
        self.assertTrue((target / "chroma_data" / "chroma.sqlite3").is_file())
        aside = [p for p in target.iterdir() if p.name.startswith("media.pre-restore-")]
        self.assertEqual(len(aside), 1)
        self.assertTrue((aside[0] / "old.txt").is_file())


class RestoreAllCommandTests(BackupTestMixin, TestCase):
    def test_restore_verify_and_drop_round_trip(self):
        result = self.make_backup()
        self.fake.counts = dict(result.manifest["database"]["tables"])
        out = io.StringIO()
        call_command(
            "restore_all", str(result.path), "--target-db", "test_restore_check",
            "--files-dir", str(self.tmp / "restored"), "--verify", "--drop-after", stdout=out,
        )
        text = out.getvalue()
        tables = len(result.manifest["database"]["tables"])
        self.assertIn(f"Row counts match for all {tables} tables", text)
        self.assertIn("uploads: 1 files (expected 1)", text)
        self.assertIn("Dropped database test_restore_check", text)
        self.assertIn("DROP DATABASE `test_restore_check`", self.fake.sql())
        self.assertTrue((self.tmp / "restored" / "media" / "avatars" / "a.png").is_file())

    def test_mounted_volume_target_is_refused_before_the_database_is_touched(self):
        result = self.make_backup()
        calls_before = len(self.fake.calls)
        target = self.tmp / "volumes"
        real_ismount = os.path.ismount
        with mock.patch("apps.core.backup.os.path.ismount",
                        side_effect=lambda p: str(p).endswith("chroma_data") or real_ismount(p)):
            with self.assertRaisesRegex(CommandError, "mount point"):
                call_command("restore_all", str(result.path), "--target-db", "test_restore_check",
                             "--files-dir", str(target), stdout=io.StringIO())
        self.assertEqual(len(self.fake.calls), calls_before)

    def test_latest_picks_the_newest_archive(self):
        self.make_backup(now=datetime(2026, 1, 1, tzinfo=timezone.utc))
        newest = self.make_backup(now=datetime(2026, 2, 1, tzinfo=timezone.utc))
        out = io.StringIO()
        call_command("restore_all", "--latest", "--target-db", "test_restore_check", "--no-files", stdout=out)
        self.assertIn(newest.path.name, out.getvalue())

    def test_row_count_mismatch_fails_the_verification(self):
        result = self.make_backup()
        counts = dict(result.manifest["database"]["tables"])
        counts["accounts_user"] = counts["accounts_user"] + 5
        self.fake.counts = counts
        with self.assertRaisesRegex(CommandError, "accounts_user"):
            call_command(
                "restore_all", str(result.path), "--target-db", "test_restore_check",
                "--no-files", "--verify", stdout=io.StringIO(),
            )

    def test_configured_database_needs_force(self):
        result = self.make_backup()
        with self.assertRaisesRegex(CommandError, "without --force"):
            call_command("restore_all", str(result.path), "--target-db", "studymate", "--no-files",
                         stdout=io.StringIO())

    def test_requires_an_explicit_target(self):
        result = self.make_backup()
        with self.assertRaisesRegex(CommandError, "--target-db"):
            call_command("restore_all", str(result.path), "--no-files", stdout=io.StringIO())
        with self.assertRaisesRegex(CommandError, "--files-dir"):
            call_command("restore_all", str(result.path), "--no-db", stdout=io.StringIO())

    def test_backup_from_newer_code_is_flagged(self):
        result = self.make_backup()
        manifest = dict(result.manifest)
        manifest["database"] = {**manifest["database"],
                                "migrations": {"documents": ["9999_from_the_future"]}}
        with mock.patch("apps.core.management.commands.restore_all.restore_database") as restore_db, \
                mock.patch("apps.core.management.commands.restore_all.extract_verified", return_value=manifest):
            out = io.StringIO()
            call_command("restore_all", str(result.path), "--target-db", "test_restore_check",
                         "--no-files", stdout=out)
        restore_db.assert_called_once()
        self.assertIn("documents.9999_from_the_future", out.getvalue())


class BackupScriptTests(SimpleTestCase):
    def test_wrapper_scripts_are_valid_and_delegate_to_manage_py(self):
        for name, command in (("backup.sh", "backup_all"), ("restore.sh", "restore_all")):
            path = REPO_ROOT / "scripts" / name
            with self.subTest(script=name):
                self.assertTrue(os.access(path, os.X_OK), f"{name} is not executable")
                subprocess.run(["sh", "-n", str(path)], check=True)
                self.assertIn(f"manage.py {command}", path.read_text())
