# Backup and restore

StudyMate keeps state in four places. One command backs up all four into a
single archive, and a second command restores it. Every file in the archive
is checked against its sha256 checksum before the restore changes anything.

| Component | Source (setting) | In the archive |
|---|---|---|
| Database (MySQL/MariaDB) | `DB_*` | `database/<DB_NAME>.sql` (`mariadb-dump`/`mysqldump --single-transaction --routines --triggers --hex-blob`) |
| Private uploads (course PDFs, slides) | `PRIVATE_UPLOAD_ROOT` (`private_uploads/`) | `uploads/...` |
| Media (avatars, generated files) | `MEDIA_ROOT` (`media/`) | `media/...` |
| Vector store (Chroma) | `CHROMA_DIR` (`chroma_data/`) | `chroma/...`, copied while the Chroma lock is held, so no worker writes during the copy |

`manifest.json` lists every file (size, sha256), the app release (`SENTRY_RELEASE`,
which defaults to the git sha), the Django and Python versions, the applied
migrations, and an exact `COUNT(*)` for every table.

Archives are named `studymate-YYYYmmdd-HHMMSS.tar.gz` (UTC). They are written
as `*.partial` and renamed only when complete, and they get mode `0600` in a
`0700` directory. **They hold user data and password hashes**, so treat them
as secrets. `backups/` is git-ignored.

## Requirements

- MySQL/MariaDB client binaries on the machine that runs the command
  (`apt install mariadb-client` or `default-mysql-client`; the Docker image
  includes them). Set `BACKUP_MYSQLDUMP` / `BACKUP_MYSQL_CLIENT` to use
  specific binaries.
- The database user needs `SELECT, SHOW VIEW, TRIGGER, LOCK TABLES` on the
  app database (the app user has `ALL`). To restore into a new database it
  also needs `CREATE`. The local dev user is granted `test\_%` databases, so
  restore drills use `test_restore_check`.
- The credentials are written to a temporary `[client]` option file (mode
  0600, deleted afterwards) and passed with `--defaults-extra-file`. They
  never appear on the command line, where `ps` would show them.

## Back up

```sh
scripts/backup.sh                                   # = python manage.py backup_all
scripts/backup.sh --output-dir /srv/backups --keep-daily 14 --keep-weekly 8
scripts/backup.sh --no-prune                        # do not apply retention
```

On Windows, or without `sh`, run `python manage.py backup_all [options]`.

| Env var | Default | Meaning |
|---|---|---|
| `BACKUP_DIR` | `backups` | Archive directory (a relative path is resolved against the project) |
| `BACKUP_KEEP_DAILY` | `7` | Keep the newest archive from each of the last N days that have backups |
| `BACKUP_KEEP_WEEKLY` | `4` | Also keep the newest archive from each of the last M ISO weeks |
| `BACKUP_MYSQLDUMP`, `BACKUP_MYSQL_CLIENT` | auto | Paths to the binaries |
| `BACKUP_INTERVAL_SECONDS` | `86400` | Interval of the `backup` service in docker-compose |

Retention counts only the days and weeks that **have** backups. If backups
stop, the last ones are kept rather than aged out. Retention deletes only
files named `studymate-<stamp>.tar.gz`; nothing else in the directory is touched.

Scheduling:

- **Docker Compose**: the `backup` service runs `backup_all` every
  `BACKUP_INTERVAL_SECONDS` into the `backups` volume.
- **cron**: `30 2 * * * /srv/studymate/scripts/backup.sh >> /var/log/studymate-backup.log 2>&1`
- Failures exit with a non-zero code, log to `studymate.backup`, and are sent to Sentry when `SENTRY_DSN` is set.

**Off-site copies**: a backup stored on the same disk as the data does not
survive the loss of that disk. Copy the archives off the host (for example
`rclone copy backups/ remote:studymate-backups`, or S3 with a lifecycle rule).
To encrypt them at rest, use `age`/`gpg` before you upload
(`age -r <recipient> -o x.tar.gz.age x.tar.gz`).

## Restore

`restore_all` does not overwrite anything implicitly. You choose where the
database goes (`--target-db`) and where the files go (`--files-dir`).

```sh
# Restore drill: load the newest archive into a scratch DB, compare counts, drop it
scripts/restore.sh --latest --target-db test_restore_check --files-dir /tmp/restore-check --verify --drop-after

# Restore a specific archive next to production (inspect before switching)
scripts/restore.sh backups/studymate-20261112-104437.tar.gz --target-db studymate_restored --files-dir /srv/studymate-restored --verify
```

Safety rules:

- The archive is unpacked into a temp dir and **every file's size and sha256
  is checked first**. A damaged or tampered archive is rejected before any
  database or directory is changed.
- The configured database (`DB_NAME`) is refused unless `--force` is given.
  A target that already has tables is also refused without `--force`.
- Database names must match `[A-Za-z0-9_]{1,64}` (no SQL injection through `--target-db`).
- Existing `private_uploads/`, `media/` and `chroma_data/` in `--files-dir`
  are renamed to `<name>.pre-restore-<stamp>`, never deleted.
- A backup that contains migrations this code base does not know (taken by a
  newer release) produces a warning. Restore it with that release.
- `--verify` fails (exit code 1) if any table's row count or any component's
  file count differs from the manifest.

### Full disaster recovery (replace production)

1. Stop the writers: `docker compose stop web worker beat` (or stop
   gunicorn/celery). Taking a fresh backup of the broken state first is cheap insurance.
2. Restore the database over the live one and put the files where the settings point:
   ```sh
   scripts/restore.sh backups/studymate-<stamp>.tar.gz --target-db "$DB_NAME" --force --files-dir /srv/studymate --verify
   ```
   (`--files-dir` is the directory that contains `private_uploads/`, `media/`
   and `chroma_data/`, which is the project directory in a default install.)
3. `python manage.py migrate` (a no-op unless the code is newer than the backup).
4. Start the services and check `GET /health/?deep=1`. Then log in and open a
   document and a tutor answer with citations (this checks the Chroma store).
5. When everything works, delete the `*.pre-restore-*` directories.

### Docker

Volumes are mount points and cannot be renamed aside, so `restore_all`
refuses a `--files-dir` whose data directories are mounts. It checks this
before the database is touched. Restore the files into a staging directory
in the `backups` volume, then copy them into the volumes:

```sh
docker compose stop web worker beat
docker compose run --rm backup sh -c 'python manage.py restore_all /app/backups/studymate-<stamp>.tar.gz \
    --target-db "$DB_NAME" --force --files-dir /app/backups/restore-staging --verify'
docker compose run --rm backup sh -c 'for d in private_uploads media chroma_data; do
    find "/app/$d" -mindepth 1 -delete && cp -a "/app/backups/restore-staging/$d/." "/app/$d/"; done'
docker compose up -d && curl -fsS https://<host>/health/
docker compose run --rm backup rm -rf /app/backups/restore-staging
```

Restoring with `--force` into a non-empty database replays the dump, which
starts with `DROP TABLE IF EXISTS` for each table it contains. Tables that
exist in the live database but **not** in the backup are left in place. For a
clean slate, drop and recreate the database first.

## Verified results (dev data, MariaDB 11.8 at 127.0.0.1:3307, 2026-11-12)

These were real runs on the development database, not a simulation.

```
$ scripts/backup.sh
Backup written: backups/studymate-20261112-104437.tar.gz
  size 9112278 bytes; database mysql (48 tables, 1864 rows, mariadb-dump)
  database: 1 files, 1102050 bytes
  uploads: 8 files, 4846396 bytes
  media: 509 files, 3767554 bytes
  chroma: 7 files, 11002644 bytes
(1.5 s wall time)

$ scripts/restore.sh --latest --target-db test_restore_check --files-dir <scratch> --verify --drop-after
Archive studymate-20261112-104437.tar.gz: created 2026-11-12T10:44:37+00:00, release studymate@bfc27acbba9a, 525 files verified (sha256).
Database restored into test_restore_check.
Row counts match for all 48 tables (1864 rows).
Files restored into <scratch>:
  uploads: 8 files (expected 8)
  media: 509 files (expected 509)
  chroma: 7 files (expected 7)
Dropped database test_restore_check.
Verification passed.
(1.7 s wall time)
```

A second independent check restored the same archive again and compared the
live database with the restored copy directly:

| Table | Live | Restored |
|---|---:|---:|
| accounts_user | 32 | 32 |
| courses_course | 13 | 13 |
| documents_document | 7 | 7 |
| documents_chunk | 71 | 71 |
| quizzes_quiz | 36 | 36 |
| quizzes_question | 196 | 196 |
| quizzes_flashcard | 89 | 89 |
| chat_message | 94 | 94 |
| planner_personaltask | 4 | 4 |
| notifications_notification | 5 | 5 |
| Chroma collection `studymate` (vectors) | 74 | 74 |

- `DB_NAME=test_restore_check manage.py migrate --check` exited 0: the
  restored schema is complete and has no unapplied migrations for this code.
- The restored Chroma directory opened with `chromadb.PersistentClient`
  and returned the same vector count as the live store.
- `test_restore_check` was dropped afterwards (`SHOW DATABASES LIKE
  'test_restore_check'` returned nothing), and the scratch files were deleted.

Re-run the drill monthly and after every schema-heavy release. A backup that
has never been restored is not a backup.

## Caveats

- Row counts in the manifest are taken just **before** the dump. The dump is
  a consistent snapshot (`--single-transaction`), but a write in the
  millisecond window between the two shows up as a `--verify` difference on
  that table. If that happens, re-run the drill. A persistent difference is a real problem.
- `--single-transaction` gives a consistent snapshot for InnoDB tables, which
  is every StudyMate table.
- The SQLite fallback (local quick look only) uses the SQLite online-backup
  API, and `--target-db` is then a file path.
- `manage.py backup_db` (JSON fixture via `dumpdata`) still exists for
  portable exports between database vendors. It is not a backup: it has no
  files, no vector store, and no checksums. `backup_db --format sql` runs `backup_all`.

Tests: `apps/core/tests_backup.py` (27 tests: defaults-file handling,
no password on argv, dump flags, manifest and checksums, tamper detection,
retention, restore guards (including mounted volumes), the restore/verify/drop
round trip, and the wrapper scripts). They mock the MySQL binaries and pass on SQLite and MySQL.
