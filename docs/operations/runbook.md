# StudyMate runbook

For operators of a Docker Compose deployment (`docker-compose.yml`). The
same steps apply to a bare-metal install: replace `docker compose run --rm
web <cmd>` with `.venv/bin/python manage.py <cmd>`. Architecture:
[../ARCHITECTURE.md](../ARCHITECTURE.md).

## Contents

1. [First deploy](#1-first-deploy)
2. [Routine deploy (upgrade)](#2-routine-deploy-upgrade)
3. [Migrations](#3-migrations)
4. [Rollback](#4-rollback)
5. [Rotate secrets](#5-rotate-secrets)
6. [Backup and restore](#6-backup-and-restore)
7. [Incident checklist](#7-incident-checklist)
8. [Logs, metrics, health](#8-logs-metrics-health)
9. [Known failure modes](#9-known-failure-modes)

## 1. First deploy

```bash
git clone <repo> /srv/studymate && cd /srv/studymate
cp .env.production.example .env && chmod 600 .env
# Required: DJANGO_SECRET_KEY, DJANGO_ALLOWED_HOSTS, DJANGO_CSRF_TRUSTED_ORIGINS,
#           SITE_URL (public base URL, used in every email link),
#           DB_PASSWORD, DB_ROOT_PASSWORD, GEMINI_API_KEY (or AI_FALLBACK_ENABLED=1),
#           EMAIL_*; recommended: SENTRY_DSN, SENTRY_FRONTEND_DSN, VAPID_* (web push)
python3 -c "from secrets import token_urlsafe; print(token_urlsafe(64))"   # a secret key
docker compose run --rm web python manage.py generate_vapid_keys            # optional, web push
GIT_SHA=$(git rev-parse --short=12 HEAD) docker compose up -d --build
docker compose ps                          # migrate: exited (0); web/worker: healthy
docker compose run --rm web python manage.py createsuperuser
curl -fsS https://<host>/health/
```

Put TLS in front (nginx/Caddy/load balancer). Forward `X-Forwarded-Proto`,
**overwrite** `X-Forwarded-For`, set `client_max_body_size` to at least
`MAX_UPLOAD_MB`, and enable `proxy_next_upstream error timeout` for idempotent
requests. Then set `NUM_PROXIES=1`, `DJANGO_SECURE_SSL_REDIRECT=1` and
`DJANGO_SECURE_HSTS_SECONDS=31536000`. Register the uptime monitor described in
[deploy/uptime.md](../../deploy/uptime.md).

## 2. Routine deploy (upgrade)

1. Check that CI on the commit you deploy is green: tests on MySQL, a fresh
   bundle, security scans, and the Docker build.
2. Take a backup before the upgrade:
   `docker compose exec backup python manage.py backup_all --no-prune`.
3. Build and roll:
   ```bash
   git fetch && git checkout <tag-or-sha>
   export GIT_SHA=$(git rev-parse --short=12 HEAD) IMAGE_TAG=$GIT_SHA
   docker compose build
   docker compose up -d        # migrate runs first; web/worker/beat restart after it succeeds
   ```
4. Verify:
   - `docker compose ps`: `migrate` is "exited (0)", and the others are up or healthy.
   - `curl -fsS https://<host>/health/` returns 200.
   - `curl -s https://<host>/api/config/` shows the new `release`.
   - Sentry shows no new issues for that release.
   - Log in, open a document and ask the tutor one question.

`IMAGE_TAG` keeps the previous image available under its own tag, which
makes a rollback a re-tag rather than a rebuild.

## 3. Migrations

- Migrations run **only** in the one-shot `migrate` service. It waits for
  the database (up to `DB_WAIT_TRIES` x `DB_WAIT_SECONDS`), runs
  `migrate --noinput`, and exits. The web, worker and beat services start
  only when it exits 0. If it fails, the old containers keep running.
  Check it with `docker compose logs migrate`.
- Run migrations by hand: `docker compose run --rm migrate`. Inspect the
  state with `docker compose run --rm web python manage.py showmigrations`.
- Write migrations to be **backward compatible for one release**. Add
  nullable columns or columns with defaults first, deploy, backfill, then
  tighten the constraint in the next release. Never rename or drop a column
  that the running release still reads. This keeps a rollback possible
  without restoring the database.
- Large tables: test the migration on a restored copy first
  (`scripts/restore.sh --latest --target-db test_migration_check --no-files`,
  then `DB_NAME=test_migration_check python manage.py migrate`, and time it).

## 4. Rollback

**Code only** (the migrations of the bad release are backward compatible, which is the normal case):

```bash
export IMAGE_TAG=<previous-sha>        # the image built in the previous deploy
docker compose up -d --no-build web worker beat
```

**The schema must go back too:** either reverse the release's migrations
*before* switching images (`docker compose run --rm web python manage.py
migrate <app> <previous_migration>`, only if they are reversible), or
restore the pre-deploy backup (section 6). A restore loses every write made
since that backup, so tell users first.

## 5. Rotate secrets

| Secret | How | Effect on users |
|---|---|---|
| `DJANGO_SECRET_KEY` | Generate a new key. Move the old one to `DJANGO_SECRET_KEY_FALLBACKS`, set the new one, `docker compose up -d`. Remove the fallback after 2 weeks (session lifetime). | None. Sessions, CSRF and reset links keep working through the fallback. Without the fallback, everyone is logged out and outstanding reset/verification links stop working. |
| `DB_PASSWORD` | `ALTER USER 'studymate'@'%' IDENTIFIED BY '<new>';` in `docker compose exec db mysql -uroot -p`, then update `.env` and run `docker compose up -d`. The `backup` service picks the new value up from `.env` as well. | Brief reconnects only |
| `DB_ROOT_PASSWORD` | `ALTER USER 'root'@'%' ...` / `'root'@'localhost'`, then update `.env` (it is only used by the db healthcheck) | None |
| `GEMINI_API_KEY` | Create a new key in Google AI Studio, update `.env`, `docker compose up -d web worker`, then delete the old key | None |
| `EMAIL_HOST_PASSWORD`, `SENTRY_DSN` | Update `.env`, `docker compose up -d` | None |
| `VAPID_*` | Avoid it: every push subscription is bound to the public key. After a rotation, users must re-enable push | Push stops until users re-subscribe |
| API tokens | Users revoke their own in `#/settings`. To revoke everyone's (staff), run `ApiToken.objects.update(revoked_at=now())` in `manage.py shell` | API clients must log in again |
| Leaked backup archive | Treat it as a leak of every password hash and all user data. Rotate `DJANGO_SECRET_KEY` (without a fallback), force password resets, follow your breach procedure | |

After any rotation, `grep` the deploy logs and the CI output for the old
value. It must never appear in the repo (`git grep -F` for the value, but
print key names only).

## 6. Backup and restore

The full procedure, with real verified results, is in [backup-restore.md](backup-restore.md). In short:

```bash
docker compose exec backup python manage.py backup_all             # on demand
docker compose exec backup ls -l /app/backups                       # archives
docker compose exec backup python manage.py restore_all --latest \
    --target-db test_restore_check --no-files --verify --drop-after # monthly drill
```

Disaster recovery: stop `web worker beat`. Restore the database and the
files into a staging directory, then copy the files into the volumes (they
are mount points and cannot be replaced in place). The exact commands are in
[backup-restore.md, "Docker"](backup-restore.md#docker). Then run
`docker compose up -d` and check `/health/?deep=1`.

## 7. Incident checklist

1. **Acknowledge** the alert and note the start time (UTC).
2. **Scope:** check `GET /health/`. Its `checks` show which dependency
   (database, cache, vector store, AI provider, worker) is failing. Then
   `docker compose ps`, Sentry (new issues, error rate by release), and the
   latest deploy (`/api/config/` release).
3. **Stabilise** before you diagnose:
   - A bad deploy is the most common cause, so roll back (section 4).
   - Database down: `docker compose logs db`, check disk space with `df -h`
     (watch the volume), then `docker compose restart db`.
   - Redis down: the app keeps serving but the rate limits fall back to
     per-process memory. Restart redis.
   - Worker stuck: documents stay "processing". Check
     `docker compose logs worker` and the `/health/` worker heartbeat, then
     `docker compose restart worker`. Re-queue a document from the staff
     console (`#/admin` -> documents -> re-process).
   - Tutor errors or slowness: check the Gemini status page and quota. As a
     temporary measure, `AI_FALLBACK_ENABLED=1` keeps the app usable with
     extractive answers.
   - Abuse or a traffic spike: tighten `RATE_LIMIT_*` in `.env`, then
     `docker compose up -d web`.
4. **Communicate:** post status and an ETA to users (the support inbox `#/support` for affected students).
5. **Recover data** if needed (section 6), then verify integrity with
   `restore_all --verify` counts and `vector_status`.
6. **Post-incident:** write a timeline, root cause, and follow-ups (a test, an
   alert, a runbook change) within 5 working days.

## 8. Logs, metrics, health

- **Logs:** `docker compose logs -f web worker beat`. With `LOG_FORMAT=json`,
  each line is one JSON object with `timestamp`, `level`, `logger`, `message`,
  `request_id`, `user_id`, `path`. With `LOG_REQUESTS=1` (the default for
  JSON), there is also one access line per request with `method`, `status`
  and `duration_ms`. Follow a single request with `... | grep '"request_id": "<id>"'`.
  The same id is in the `X-Request-ID` response header and on the Sentry event.
- **Slow endpoints:** `jq 'select(.duration_ms > 1000) | [.path, .duration_ms]'` over the web log.
- **Errors:** Sentry, tagged with `environment` and `release` (the git sha).
  Browser errors are reported too when `SENTRY_FRONTEND_DSN` is set.
- **Health:** `/health/` returns 200 or 503 with per-dependency checks.
  `/health/?deep=1` also counts the vectors; it needs the
  `X-Health-Secret: $HEALTH_CHECK_SECRET` header. The Docker HEALTHCHECK and
  the compose web healthcheck use `/health/`. See [deploy/uptime.md](../../deploy/uptime.md).
- **AI cost:** `docker compose run --rm web python manage.py ai_cost_report`,
  and the staff console usage page.
- **Capacity reference:** [../performance/load-test.md](../performance/load-test.md)
  (about 100 req/s on 4 CPUs; the tutor is limited by threads).

## 9. Known failure modes

| Symptom | Cause | Fix |
|---|---|---|
| "Database returned an invalid datetime value" in admin/analytics | MySQL time zone tables missing (a non-Docker MySQL) | `mysql_tzinfo_to_sql /usr/share/zoneinfo \| mysql -u root -p mysql` (README, Local MySQL) |
| Tutor: "Error finding id" / empty results after many uploads | Chroma index out of sync between processes | `python manage.py vector_status`; `python manage.py reindex_vectors --drop` |
| UI is an old version after a deploy | Service worker cache, or a stale committed bundle | CI checks the bundle; users get the new version on the next load (the `sw.js` cache version bump) |
| 403 "CSRF cookie not set" from the SPA | Missing `DJANGO_CSRF_TRUSTED_ORIGINS` for the public origin, or the proxy drops cookies | Set the origin with its scheme; check the proxy |
| Every client shares one rate-limit bucket | `NUM_PROXIES` wrong behind the proxy | Set `NUM_PROXIES` to the number of proxies, and make the proxy overwrite `X-Forwarded-For` |
| Emails link to `http://127.0.0.1:8000` | `SITE_URL` not set for production | Set `SITE_URL` (compose refuses to start without it) |
| `migrate` exits 1 at boot | Database unreachable or a migration failed | `docker compose logs migrate`; the old containers keep running |
