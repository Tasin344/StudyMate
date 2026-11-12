#!/usr/bin/env sh
# Restore a backup archive (checksums verified first).
# Examples:
#   scripts/restore.sh backups/studymate-20261112-023000.tar.gz --target-db studymate_restored --files-dir /srv/restore --verify
#   scripts/restore.sh --latest --target-db test_restore_check --no-files --verify --drop-after   # restore drill
# Restoring over the live database needs --target-db <DB_NAME> --force (stop web/worker/beat first).
# All options: scripts/restore.sh --help   (wraps `manage.py restore_all`)
set -eu
cd "$(dirname "$0")/.."
if [ -n "${PYTHON:-}" ]; then
  py="$PYTHON"
elif [ -x .venv/bin/python ]; then
  py=.venv/bin/python
else
  py=python3
fi
exec "$py" manage.py restore_all "$@"
