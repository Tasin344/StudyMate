#!/bin/sh
# Entry point of the StudyMate image (every compose service uses it).
#
#   entrypoint.sh migrate      wait for the database, apply migrations, exit
#                              (the one-shot "migrate" service)
#   entrypoint.sh <command>    run <command> (gunicorn, celery ..., python manage.py ...)
#
# Migrations run only in the "migrate" service, never in every web/worker
# container (they would race for the migration lock).  For a single
# container without compose, set MIGRATE_ON_START=1.
set -eu

wait_for_db() {
    tries=0
    until python manage.py check --database default >/dev/null 2>&1; do
        tries=$((tries + 1))
        if [ "$tries" -ge "${DB_WAIT_TRIES:-30}" ]; then
            echo "entrypoint: database still unreachable after $tries attempts; giving up." >&2
            python manage.py check --database default >&2 || true
            exit 1
        fi
        echo "entrypoint: waiting for the database (attempt $tries)" >&2
        sleep "${DB_WAIT_SECONDS:-2}"
    done
}

if [ "${1:-}" = "migrate" ]; then
    wait_for_db
    exec python manage.py migrate --noinput
fi

if [ "${MIGRATE_ON_START:-0}" = "1" ]; then
    wait_for_db
    python manage.py migrate --noinput
fi

exec "$@"
