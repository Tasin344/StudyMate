"""Full backups: database dump, private uploads, media and the vector store.

``create_backup`` writes one ``studymate-YYYYmmdd-HHMMSS.tar.gz`` (UTC) with::

    manifest.json            sizes + sha256 of every file, app release,
                             migration state and per-table row counts
    database/<name>.sql      mariadb-dump/mysqldump --single-transaction
    database/<name>.sqlite3  (SQLite deployments: online backup API copy)
    uploads/...              PRIVATE_UPLOAD_ROOT
    media/...                MEDIA_ROOT
    chroma/...               CHROMA_DIR (copied while holding the Chroma lock)

``restore_backup`` verifies every checksum before it touches anything, then
loads the dump into a *target* database (never the configured one unless
forced) and unpacks the files into a target directory.

MySQL credentials are passed to the client binaries through a temporary
``--defaults-extra-file`` (mode 0600, deleted afterwards), never on the
command line where ``ps`` would show them.
"""

from __future__ import annotations

import hashlib
import io
import json
import logging
import os
import platform
import re
import shutil
import sqlite3
import subprocess
import tarfile
import tempfile
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

import django
from django.conf import settings
from django.db import connections

logger = logging.getLogger("studymate.backup")

FORMAT_VERSION = 1
ARCHIVE_RE = re.compile(r"^studymate-(\d{8}-\d{6})\.tar\.gz$")
STAMP_FORMAT = "%Y%m%d-%H%M%S"
#: Identifiers that may be interpolated into SQL (database and table names).
_IDENTIFIER_RE = re.compile(r"^[A-Za-z0-9_]{1,64}$")
#: Files that must never be archived (lock files, editor droppings).
_SKIP_NAMES = {".studymate.chroma.lock", ".DS_Store"}

DUMP_FLAGS = (
    "--single-transaction",
    "--routines",
    "--triggers",
    "--hex-blob",
    "--no-tablespaces",
    "--default-character-set=utf8mb4",
)


class BackupError(RuntimeError):
    """A backup or restore step failed; the message is safe to show."""


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def check_identifier(name: str) -> str:
    if not _IDENTIFIER_RE.match(name or ""):
        raise BackupError(f"Refusing unsafe database/table name {name!r}.")
    return name


@dataclass
class DbConfig:
    vendor: str  # "mysql" or "sqlite"
    name: str
    user: str = ""
    password: str = ""
    host: str = ""
    port: str = ""

    @classmethod
    def from_settings(cls, alias: str = "default") -> "DbConfig":
        conf = settings.DATABASES[alias]
        engine = conf["ENGINE"]
        if "mysql" in engine:
            return cls(
                vendor="mysql",
                name=str(conf["NAME"]),
                user=str(conf.get("USER") or ""),
                password=str(conf.get("PASSWORD") or ""),
                host=str(conf.get("HOST") or "127.0.0.1"),
                port=str(conf.get("PORT") or "3306"),
            )
        if "sqlite" in engine:
            return cls(vendor="sqlite", name=str(conf["NAME"]))
        raise BackupError(f"Unsupported database engine {engine!r}.")


def _option_value(value: str) -> str:
    """Quote a value for a MySQL option file."""
    escaped = value.replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'


@contextmanager
def mysql_defaults_file(cfg: DbConfig):
    """A temporary ``[client]`` option file with the credentials (mode 0600)."""
    fd, path = tempfile.mkstemp(prefix="studymate-my-", suffix=".cnf")
    try:
        os.chmod(path, 0o600)
        lines = ["[client]", f"user={_option_value(cfg.user)}", f"host={_option_value(cfg.host)}"]
        lines.append(f"port={int(cfg.port)}")
        if cfg.password:
            lines.append(f"password={_option_value(cfg.password)}")
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write("\n".join(lines) + "\n")
        yield path
    finally:
        try:
            os.unlink(path)
        except FileNotFoundError:
            pass


def find_binary(override: str, candidates: tuple[str, ...]) -> str:
    if override:
        return override
    for name in candidates:
        found = shutil.which(name)
        if found:
            return found
    raise BackupError(
        f"None of {', '.join(candidates)} is installed; install the MySQL/MariaDB "
        "client (e.g. apt install mariadb-client) or set BACKUP_MYSQLDUMP/BACKUP_MYSQL_CLIENT."
    )


def dump_binary() -> str:
    return find_binary(getattr(settings, "BACKUP_MYSQLDUMP", ""), ("mariadb-dump", "mysqldump"))


def client_binary() -> str:
    return find_binary(getattr(settings, "BACKUP_MYSQL_CLIENT", ""), ("mariadb", "mysql"))


def _run(cmd: list[str], **kwargs) -> subprocess.CompletedProcess:
    result = subprocess.run(cmd, stderr=subprocess.PIPE, **kwargs)
    if result.returncode != 0:
        stderr = (result.stderr or b"").decode("utf-8", "replace").strip()
        raise BackupError(f"{Path(cmd[0]).name} failed (exit {result.returncode}): {stderr[-800:]}")
    return result


# ---------------------------------------------------------------------------
# Database
# ---------------------------------------------------------------------------


def dump_database(cfg: DbConfig, out_path: Path) -> str:
    """Dump the database to ``out_path``; returns a description of the tool."""
    if cfg.vendor == "mysql":
        binary = dump_binary()
        with mysql_defaults_file(cfg) as cnf, open(out_path, "wb") as out:
            _run([binary, f"--defaults-extra-file={cnf}", *DUMP_FLAGS, cfg.name], stdout=out)
        return Path(binary).name
    connection = connections["default"]
    connection.ensure_connection()
    target = sqlite3.connect(out_path)
    try:
        connection.connection.backup(target)
    finally:
        target.close()
    return "sqlite3-backup"


def table_row_counts(alias: str = "default") -> dict[str, int]:
    """Exact ``COUNT(*)`` of every table of an installed model."""
    connection = connections[alias]
    counts = {}
    with connection.cursor() as cursor:
        for table in sorted(connection.introspection.django_table_names(only_existing=True)):
            quoted = connection.ops.quote_name(table)
            cursor.execute(f"SELECT COUNT(*) FROM {quoted}")  # noqa: S608 - name from introspection
            counts[table] = cursor.fetchone()[0]
    return counts


def migration_state(alias: str = "default") -> dict[str, list[str]]:
    from django.db.migrations.recorder import MigrationRecorder

    state: dict[str, list[str]] = {}
    for app, name in sorted(MigrationRecorder(connections[alias]).applied_migrations()):
        state.setdefault(app, []).append(name)
    return state


def count_rows_in(cfg: DbConfig, database: str, tables: list[str]) -> dict[str, int]:
    """Row counts of ``tables`` in another database (the restore target)."""
    if not tables:
        return {}
    if cfg.vendor == "sqlite":
        conn = sqlite3.connect(database)
        try:
            return {
                t: conn.execute(f'SELECT COUNT(*) FROM "{check_identifier(t)}"').fetchone()[0]  # noqa: S608
                for t in tables
            }
        finally:
            conn.close()
    sql = " UNION ALL ".join(
        f"SELECT '{check_identifier(t)}', COUNT(*) FROM `{t}`" for t in tables  # noqa: S608
    )
    with mysql_defaults_file(cfg) as cnf:
        result = _run(
            [client_binary(), f"--defaults-extra-file={cnf}", "-N", "-B", check_identifier(database), "-e", sql],
            stdout=subprocess.PIPE,
        )
    counts = {}
    for line in result.stdout.decode().splitlines():
        table, _, value = line.partition("\t")
        if table:
            counts[table] = int(value)
    return counts


# ---------------------------------------------------------------------------
# Backup
# ---------------------------------------------------------------------------


def file_sources() -> dict[str, Path]:
    return {
        "uploads": Path(settings.PRIVATE_UPLOAD_ROOT),
        "media": Path(settings.MEDIA_ROOT),
        "chroma": Path(settings.CHROMA_DIR),
    }


def _iter_files(root: Path):
    if not root.is_dir():
        return
    for path in sorted(root.rglob("*")):
        if path.is_file() and not path.is_symlink() and path.name not in _SKIP_NAMES:
            yield path


def _chroma_guard(path: Path):
    """Hold the vector-store lock so no worker writes while it is copied."""
    try:
        from apps.ai_engine.chroma_lock import chroma_lock
    except ImportError:  # pragma: no cover - the app is always installed
        return nullcontext()
    return chroma_lock(path, timeout=120)


@dataclass
class BackupResult:
    path: Path
    manifest: dict
    pruned: list[Path] = field(default_factory=list)


def create_backup(output_dir: Path, now: datetime | None = None) -> BackupResult:
    """Write a full backup archive into ``output_dir`` and return it."""
    now = now or datetime.now(timezone.utc)
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(output_dir, 0o700)
    except OSError:
        pass
    final = output_dir / f"studymate-{now.strftime(STAMP_FORMAT)}.tar.gz"
    partial = final.with_name(final.name + ".partial")
    cfg = DbConfig.from_settings()

    manifest: dict = {
        "format": FORMAT_VERSION,
        "created_at": now.isoformat(),
        "app": {
            "release": getattr(settings, "SENTRY_RELEASE", ""),
            "django": django.get_version(),
            "python": platform.python_version(),
        },
        "database": {"vendor": cfg.vendor, "name": cfg.name},
        "components": {},
        "files": {},
    }

    with tempfile.TemporaryDirectory(prefix="studymate-backup-") as tmp:
        dump_name = f"database/{cfg.name}.sql" if cfg.vendor == "mysql" else "database/db.sqlite3"
        dump_path = Path(tmp) / "dump"
        # Counts first, dump second: with --single-transaction the dump is a
        # consistent snapshot; counts taken just before it match unless rows
        # are written in between (then the restore check reports the drift).
        manifest["database"]["tables"] = table_row_counts()
        manifest["database"]["migrations"] = migration_state()
        manifest["database"]["tool"] = dump_database(cfg, dump_path)
        manifest["database"]["dump"] = dump_name

        with tarfile.open(partial, "w:gz") as tar:
            def add(path: Path, arcname: str) -> int:
                size = path.stat().st_size
                manifest["files"][arcname] = {"size": size, "sha256": sha256_file(path)}
                tar.add(path, arcname=arcname, recursive=False)
                return size

            manifest["components"]["database"] = {"files": 1, "bytes": add(dump_path, dump_name)}
            for component, root in file_sources().items():
                guard = _chroma_guard(root) if component == "chroma" and root.is_dir() else nullcontext()
                files = total = 0
                with guard:
                    for path in _iter_files(root):
                        total += add(path, f"{component}/{path.relative_to(root).as_posix()}")
                        files += 1
                manifest["components"][component] = {"source": str(root), "files": files, "bytes": total}

            payload = json.dumps(manifest, indent=2, sort_keys=True).encode()
            info = tarfile.TarInfo("manifest.json")
            info.size = len(payload)
            info.mtime = int(now.timestamp())
            info.mode = 0o600
            tar.addfile(info, io.BytesIO(payload))

    os.chmod(partial, 0o600)
    os.replace(partial, final)
    logger.info(
        "Backup written: %s (%d files, %d bytes)",
        final, len(manifest["files"]), final.stat().st_size,
    )
    return BackupResult(path=final, manifest=manifest)


# ---------------------------------------------------------------------------
# Retention
# ---------------------------------------------------------------------------


def backup_stamp(path: Path) -> datetime | None:
    match = ARCHIVE_RE.match(path.name)
    if not match:
        return None
    return datetime.strptime(match.group(1), STAMP_FORMAT).replace(tzinfo=timezone.utc)


def select_to_keep(stamps: list[datetime], keep_daily: int, keep_weekly: int) -> set[datetime]:
    """Grandfather-father-son: newest backup of each of the last N days and M ISO weeks."""
    keep: set[datetime] = set()
    days: set = set()
    weeks: set = set()
    for stamp in sorted(stamps, reverse=True):
        day = stamp.date()
        week = stamp.isocalendar()[:2]
        if day not in days and len(days) < keep_daily:
            days.add(day)
            keep.add(stamp)
        if week not in weeks and len(weeks) < keep_weekly:
            weeks.add(week)
            keep.add(stamp)
    return keep


def latest_backup(directory: Path) -> Path | None:
    """The newest ``studymate-*.tar.gz`` in ``directory`` (by the stamp in its name)."""
    archives = []
    for path in Path(directory).glob("studymate-*.tar.gz"):
        stamp = backup_stamp(path)
        if stamp is not None:
            archives.append((stamp, path))
    return max(archives)[1] if archives else None


def prune_backups(directory: Path, keep_daily: int, keep_weekly: int) -> list[Path]:
    """Delete archives outside the retention policy; unrelated files are never touched."""
    archives = {}
    for path in Path(directory).glob("studymate-*.tar.gz"):
        stamp = backup_stamp(path)
        if stamp is not None:
            archives[stamp] = path
    keep = select_to_keep(list(archives), max(1, keep_daily), max(0, keep_weekly))
    removed = []
    for stamp, path in sorted(archives.items()):
        if stamp not in keep:
            path.unlink()
            removed.append(path)
            logger.info("Backup pruned by retention: %s", path.name)
    return removed


# ---------------------------------------------------------------------------
# Restore
# ---------------------------------------------------------------------------


def read_manifest(archive: Path) -> dict:
    with tarfile.open(archive, "r:gz") as tar:
        try:
            member = tar.extractfile("manifest.json")
        except KeyError as exc:
            raise BackupError(f"{archive.name} has no manifest.json; not a StudyMate backup.") from exc
        manifest = json.load(member)
    if manifest.get("format") != FORMAT_VERSION:
        raise BackupError(f"Unsupported backup format {manifest.get('format')!r}.")
    return manifest


def extract_verified(archive: Path, destination: Path) -> dict:
    """Unpack into ``destination`` and check every file against the manifest."""
    manifest = read_manifest(archive)
    with tarfile.open(archive, "r:gz") as tar:
        tar.extractall(destination, filter="data")
    problems = []
    for name, meta in manifest["files"].items():
        path = destination / name
        if not path.is_file():
            problems.append(f"missing {name}")
        elif path.stat().st_size != meta["size"] or sha256_file(path) != meta["sha256"]:
            problems.append(f"checksum mismatch {name}")
    if problems:
        raise BackupError("The archive is damaged: " + "; ".join(problems[:10]))
    return manifest


def unknown_migrations(manifest: dict) -> list[str]:
    """Migrations recorded in the backup that this code base does not have.

    A non-empty list means the backup was taken by a newer release: restore
    it with that release (or expect missing columns/tables).
    """
    from django.db.migrations.loader import MigrationLoader

    known = set(MigrationLoader(None, ignore_no_migrations=True).disk_migrations)
    return sorted(
        f"{app}.{name}"
        for app, names in manifest["database"].get("migrations", {}).items()
        for name in names
        if (app, name) not in known
    )


def compare_counts(expected: dict[str, int], actual: dict[str, int]) -> list[str]:
    """Human-readable differences between two ``{table: rows}`` maps."""
    problems = []
    for table in sorted(set(expected) | set(actual)):
        if table not in actual:
            problems.append(f"{table}: missing in the restored database")
        elif table not in expected:
            problems.append(f"{table}: not in the backup manifest")
        elif expected[table] != actual[table]:
            problems.append(f"{table}: {actual[table]} rows, expected {expected[table]}")
    return problems


def restore_database(cfg: DbConfig, manifest: dict, staging: Path, target: str, force: bool) -> None:
    dump = staging / manifest["database"]["dump"]
    if manifest["database"]["vendor"] != cfg.vendor:
        raise BackupError(
            f"The backup is a {manifest['database']['vendor']} dump; this install uses {cfg.vendor}."
        )
    if cfg.vendor == "sqlite":
        target_path = Path(target)
        if target_path.resolve() == Path(cfg.name).resolve() and not force:
            raise BackupError("Refusing to overwrite the configured SQLite database without --force.")
        if target_path.exists() and not force:
            raise BackupError(f"{target_path} exists; pass --force to replace it.")
        shutil.copyfile(dump, target_path)
        return

    check_identifier(target)
    if target == cfg.name and not force:
        raise BackupError(
            f"Refusing to restore into the configured database {target!r} without --force."
        )
    client = client_binary()
    with mysql_defaults_file(cfg) as cnf:
        existing = _run(
            [client, f"--defaults-extra-file={cnf}", "-N", "-B", "-e",
             "SELECT COUNT(*) FROM information_schema.tables WHERE table_schema = "
             f"'{target}'"],
            stdout=subprocess.PIPE,
        ).stdout.decode().strip()
        if existing not in ("", "0") and not force:
            raise BackupError(f"Database {target!r} already has {existing} tables; pass --force to overwrite.")
        _run(
            [client, f"--defaults-extra-file={cnf}", "-e",
             f"CREATE DATABASE IF NOT EXISTS `{target}` CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci"],
            stdout=subprocess.DEVNULL,
        )
        with open(dump, "rb") as fh:
            _run([client, f"--defaults-extra-file={cnf}", target], stdin=fh, stdout=subprocess.DEVNULL)


def drop_database(cfg: DbConfig, target: str) -> None:
    if cfg.vendor == "sqlite":
        if Path(target).resolve() == Path(cfg.name).resolve():
            raise BackupError("Refusing to drop the configured database.")
        Path(target).unlink(missing_ok=True)
        return
    check_identifier(target)
    if target == cfg.name:
        raise BackupError("Refusing to drop the configured database.")
    with mysql_defaults_file(cfg) as cnf:
        _run([client_binary(), f"--defaults-extra-file={cnf}", "-e", f"DROP DATABASE `{target}`"],
             stdout=subprocess.DEVNULL)


RESTORE_DIRS = {"uploads": "private_uploads", "media": "media", "chroma": "chroma_data"}


def check_files_target(files_dir: Path) -> None:
    """Refuse a ``--files-dir`` whose data directories are mount points.

    A mounted volume (Docker) cannot be renamed aside, so the restore would
    fail half-way - after the database was already replaced.  Checked
    before anything is touched.
    """
    mounted = [
        str(Path(files_dir) / name)
        for name in RESTORE_DIRS.values()
        if os.path.ismount(Path(files_dir) / name)
    ]
    if mounted:
        raise BackupError(
            f"{', '.join(mounted)} is a mount point (a Docker volume?) and cannot be replaced "
            "in place. Restore into a staging --files-dir and copy the contents into the "
            "volumes (docs/operations/backup-restore.md, 'Docker')."
        )


def restore_files(staging: Path, files_dir: Path) -> dict[str, int]:
    """Move the unpacked uploads/media/chroma into ``files_dir``.

    ``files_dir/<private_uploads|media|chroma_data>``; an existing directory is
    renamed to ``<name>.pre-restore-<stamp>`` rather than deleted.
    """
    check_files_target(files_dir)
    stamp = datetime.now(timezone.utc).strftime(STAMP_FORMAT)
    files_dir.mkdir(parents=True, exist_ok=True)
    counts = {}
    for component, dirname in RESTORE_DIRS.items():
        source = staging / component
        destination = files_dir / dirname
        if destination.exists():
            destination.rename(destination.with_name(f"{dirname}.pre-restore-{stamp}"))
        if source.is_dir():
            shutil.move(str(source), destination)
            counts[component] = sum(1 for p in destination.rglob("*") if p.is_file())
        else:
            destination.mkdir(parents=True)
            counts[component] = 0
    return counts
