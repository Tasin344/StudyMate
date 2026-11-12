#!/usr/bin/env sh
# Full backup (database dump + uploads + media + Chroma) with retention.
# Examples:
#   scripts/backup.sh                       # into BACKUP_DIR (default ./backups)
#   scripts/backup.sh --output-dir /srv/backups --keep-daily 14 --keep-weekly 8
# Cron (daily 02:30):  30 2 * * *  /srv/studymate/scripts/backup.sh >> /var/log/studymate-backup.log 2>&1
# All options: scripts/backup.sh --help   (wraps `manage.py backup_all`)
set -eu
cd "$(dirname "$0")/.."
if [ -n "${PYTHON:-}" ]; then
  py="$PYTHON"
elif [ -x .venv/bin/python ]; then
  py=.venv/bin/python
else
  py=python3
fi
exec "$py" manage.py backup_all "$@"
