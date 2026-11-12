"""Run the load test end to end against an isolated copy of the data.

    python loadtest/run_local.py                       # 25 users, 90 s, port 8010
    python loadtest/run_local.py --users 30 --duration 120s

1. restores the newest backup_all archive into the scratch database
   ``test_loadtest`` (realistic data volume; the dev database is untouched)
2. seeds the ``loadtest_NNN`` students (manage.py seed_loadtest) with a
   random password that is never printed
3. starts gunicorn with production settings (DEBUG off, gunicorn.conf.py,
   JSON logs, the local AI fallback - no paid model calls) on 127.0.0.1:PORT
4. runs Locust headless and writes CSV + HTML into reports/loadtest-<stamp>/
5. stops gunicorn, deletes the students (their files and vectors) and drops
   ``test_loadtest`` - unless --keep

Needs: MySQL/MariaDB from .env (the user may create test_* databases),
Redis, locust (requirements-dev.txt) and a backup in BACKUP_DIR.
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BIN = Path(sys.executable).parent
DB = "test_loadtest"
UUID_RE = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")


def manage(*args: str, env: dict, check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, "manage.py", *args], cwd=ROOT, env=env, check=check)


def wait_healthy(url: str, timeout: float = 60) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=5) as response:  # noqa: S310 - local URL
                if response.status == 200:
                    return
        except OSError:
            pass
        time.sleep(1)
    raise SystemExit(f"{url} did not become healthy in {timeout:.0f}s")


def summarise(stats_csv: Path) -> None:
    rows = list(csv.DictReader(stats_csv.open()))
    print(f"\n{'Endpoint':34} {'reqs':>6} {'fail':>5} {'rps':>6} {'p50':>6} {'p95':>6} {'p99':>6} {'max':>7}")
    for row in rows:
        name = row["Name"] if row["Type"] else "TOTAL"
        if row["Name"] == "Aggregated":
            name = "TOTAL"
        print(f"{(row['Type'] + ' ' + name).strip()[:34]:34} {row['Request Count']:>6} {row['Failure Count']:>5} "
              f"{float(row['Requests/s']):6.1f} {row['50%']:>6} {row['95%']:>6} {row['99%']:>6} "
              f"{float(row['Max Response Time']):7.0f}")


def _percentile(values: list[float], pct: float) -> float:
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, max(0, round(pct / 100 * len(ordered) + 0.5) - 1))]


def server_side(log: Path) -> None:
    """Time spent inside Django per endpoint, from the JSON access lines (no queueing)."""
    per: dict[str, list[float]] = {}
    for line in log.read_text().splitlines():
        if not line.startswith("{"):
            continue
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if "duration_ms" in entry and entry.get("path", "").startswith("/api/"):
            path = UUID_RE.sub("{id}", entry["path"])
            per.setdefault(f"{entry.get('method')} {path}", []).append(float(entry["duration_ms"]))
    print(f"\nServer-side (Django) time, ms\n{'Endpoint':40} {'n':>5} {'p50':>7} {'p95':>7} {'p99':>7}")
    for name, values in sorted(per.items(), key=lambda kv: -len(kv[1])):
        print(f"{name[:40]:40} {len(values):5} {_percentile(values, 50):7.1f} "
              f"{_percentile(values, 95):7.1f} {_percentile(values, 99):7.1f}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--users", type=int, default=25)
    parser.add_argument("--spawn-rate", type=float, default=5)
    parser.add_argument("--duration", default="90s")
    parser.add_argument("--port", type=int, default=8010)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--think", default="1,4",
                        help="Think time 'min,max' in seconds (default 1,4; 0.1,0.5 = stress test).")
    parser.add_argument("--keep", action="store_true", help="Keep test_loadtest, the students and the server data.")
    args = parser.parse_args()

    out = ROOT / "reports" / f"loadtest-{datetime.now():%Y%m%d-%H%M%S}"
    out.mkdir(parents=True)
    scratch = Path(tempfile.mkdtemp(prefix="studymate-loadtest-"))
    base_env = dict(os.environ)
    env = {
        **base_env,
        "DB_NAME": DB,
        "CHROMA_DIR": str(scratch / "chroma"),
        "REDIS_URL": "redis://127.0.0.1:6379/5",  # not the dev cache/broker DB
        "DJANGO_DEBUG": "0",
        "DJANGO_SECRET_KEY": secrets.token_urlsafe(64),
        "DJANGO_ALLOWED_HOSTS": "127.0.0.1,localhost",
        "DJANGO_SECURE_SSL_REDIRECT": "0",
        "SITE_URL": f"http://127.0.0.1:{args.port}",
        "GEMINI_API_KEY": "",  # never call the paid model from a load test
        "AI_FALLBACK_ENABLED": "1",
        "CELERY_TASK_ALWAYS_EAGER": "1",
        "LOG_FORMAT": "json",
        "GUNICORN_BIND": f"127.0.0.1:{args.port}",
        "GUNICORN_WORKERS": str(args.workers),
        "LOADTEST_PASSWORD": os.environ.get("LOADTEST_PASSWORD") or secrets.token_urlsafe(18),
        "LOADTEST_USERS": str(args.users),
        "LOADTEST_THINK": args.think,
    }
    server = None
    try:
        print(f"[loadtest] restoring the newest backup into {DB}")
        manage("restore_all", "--latest", "--target-db", DB, "--no-files", "--force", env=base_env)
        manage("migrate", "--noinput", env=env)
        manage("seed_loadtest", "--users", str(args.users), "--force", env=env)

        print(f"[loadtest] starting gunicorn on :{args.port} ({args.workers} workers, production settings)")
        server = subprocess.Popen(
            [str(BIN / "gunicorn"), "--config", "gunicorn.conf.py", "studymate.wsgi:application"],
            cwd=ROOT, env=env, stdout=(out / "server.log").open("w"), stderr=subprocess.STDOUT,
        )
        wait_healthy(f"http://127.0.0.1:{args.port}/health/")

        print(f"[loadtest] {args.users} users for {args.duration}")
        subprocess.run(
            [str(BIN / "locust"), "-f", "loadtest/locustfile.py", "--headless",
             "-u", str(args.users), "-r", str(args.spawn_rate), "-t", args.duration,
             "-H", f"http://127.0.0.1:{args.port}", "--csv", str(out / "stats"),
             "--html", str(out / "report.html"), "--only-summary"],
            cwd=ROOT, env=env, check=False,
        )
        summarise(out / "stats_stats.csv")
        server_side(out / "server.log")
        print(f"\n[loadtest] reports in {out}")
    finally:
        if server is not None:
            server.terminate()
            server.wait(timeout=30)
        if not args.keep:
            manage("seed_loadtest", "--delete", "--force", env=env, check=False)
            manage("shell", "-c",
                   "from apps.core.backup import DbConfig, drop_database; "
                   f"drop_database(DbConfig.from_settings(), '{DB}')",
                   env=base_env, check=False)
            shutil.rmtree(scratch, ignore_errors=True)
            print(f"[loadtest] cleaned up: students deleted, {DB} dropped")
    return 0


if __name__ == "__main__":
    sys.exit(main())
