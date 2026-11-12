#!/usr/bin/env python
"""StudyMate AI - one-command local start (development only).

    python run.py              # MySQL from .env, demo account, dev server
    python run.py --sqlite     # quick look without MySQL (throwaway SQLite DB)
    python run.py --dry-run    # print what would happen, change nothing

Steps:
  1. create .env from .env.example if it is missing
  2. install the Python packages if Django etc. cannot be imported
  3. front end: the built bundle in static/spa/dist is committed, so Node is
     NOT required.  If npm is installed and frontend/ sources are newer than
     static/spa/dist/index.html, run `npm ci` (when node_modules is missing or
     stale) and `npm run build`
  4. database: with USE_MYSQL=1, check that the MySQL server answers; if not,
     explain how to start it and stop (or use --sqlite)
  5. migrate, create the demo student (DEBUG only; never a superuser)
  6. start the development server

Windows: double-click start.bat (or `python run.py` in cmd/PowerShell).
Production uses Docker (docs/operations/runbook.md), never this script.
"""

from __future__ import annotations

import argparse
import importlib.util
import os
import shutil
import socket
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Mapping

BASE_DIR = Path(__file__).resolve().parent
MIN_PYTHON = (3, 12)
#: Imported to decide whether `pip install -r requirements.txt` is needed.
REQUIRED_MODULES = ("django", "rest_framework", "dotenv", "pymysql", "chromadb", "celery")
#: Front-end inputs; any of them newer than the built index.html means rebuild.
FRONTEND_INPUTS = ("src", "index.html", "package.json", "package-lock.json",
                   "vite.config.js", "tailwind.config.js", "postcss.config.js")
#: Seconds of slack, so files written by one `git checkout` do not look "newer".
MTIME_TOLERANCE = 2.0
TRUTHY = {"1", "true", "yes", "on"}

MYSQL_HELP = """\
MySQL is not reachable at {host}:{port} (USE_MYSQL=1 in .env).
Start the server, then run this script again:
  Windows  MySQL installer: services.msc -> start "MySQL80" (or `net start MySQL80`
           in an administrator prompt).  XAMPP: Start "MySQL" in the control panel.
  Linux    sudo systemctl start mysql      (or: sudo systemctl start mariadb)
           no sudo? a user-level MariaDB works too: README, "Local MySQL"
  macOS    brew services start mysql
  Docker   docker run -d --name studymate-mysql -p 3306:3306 \\
             -e MYSQL_ROOT_PASSWORD=<pick-one> -e MYSQL_DATABASE=studymate mysql:8.0
First time? Create the database and user as described in README, "Local MySQL",
and put DB_NAME/DB_USER/DB_PASSWORD/DB_HOST/DB_PORT in .env.
Just want a quick look?  python run.py --sqlite   (throwaway SQLite database)"""


@dataclass
class Step:
    label: str
    cmd: list[str]
    cwd: Path = BASE_DIR
    env: dict[str, str] = field(default_factory=dict)


@dataclass
class Plan:
    steps: list[Step] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    error: str = ""


# ---------------------------------------------------------------------------
# Probes (pure functions, injectable for tests)
# ---------------------------------------------------------------------------


def read_env_file(path: Path) -> dict[str, str]:
    """KEY=VALUE lines of a .env file (comments and blanks skipped)."""
    values: dict[str, str] = {}
    if not path.is_file():
        return values
    for raw in path.read_text(encoding="utf-8-sig").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip().removeprefix("export ").strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        values[key] = value
    return values


def effective_env(dotenv: Mapping[str, str], environ: Mapping[str, str]) -> dict[str, str]:
    """Process environment wins over .env, exactly like python-dotenv in settings.py."""
    return {**dotenv, **environ}


def uses_mysql(env: Mapping[str, str]) -> bool:
    return bool(env.get("DB_NAME")) and env.get("USE_MYSQL", "1").strip().lower() in TRUTHY


def debug_on(env: Mapping[str, str]) -> bool:
    return env.get("DJANGO_DEBUG", "").strip().lower() in TRUTHY


def newest_mtime(paths) -> float:
    newest = 0.0
    for path in paths:
        if path.is_dir():
            for child in path.rglob("*"):
                if child.is_file():
                    newest = max(newest, child.stat().st_mtime)
        elif path.is_file():
            newest = max(newest, path.stat().st_mtime)
    return newest


def frontend_is_stale(base: Path) -> tuple[bool, bool]:
    """(bundle missing, sources newer than the bundle)."""
    index = base / "static" / "spa" / "dist" / "index.html"
    if not index.is_file():
        return True, True
    sources = newest_mtime(base / "frontend" / name for name in FRONTEND_INPUTS)
    return False, sources > index.stat().st_mtime + MTIME_TOLERANCE


def node_modules_stale(base: Path) -> bool:
    """npm ci is needed: no node_modules, or the lockfile changed since the last install."""
    frontend = base / "frontend"
    marker = frontend / "node_modules" / ".package-lock.json"
    lock = frontend / "package-lock.json"
    if not marker.is_file():
        return True
    return lock.is_file() and lock.stat().st_mtime > marker.stat().st_mtime + MTIME_TOLERANCE


def missing_modules(names=REQUIRED_MODULES) -> list[str]:
    return [name for name in names if importlib.util.find_spec(name) is None]


def tcp_reachable(host: str, port: int, timeout: float = 2.0) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


# ---------------------------------------------------------------------------
# The plan
# ---------------------------------------------------------------------------


def build_plan(
    args: argparse.Namespace,
    env: Mapping[str, str],
    *,
    base: Path = BASE_DIR,
    python: str = sys.executable,
    npm: str | None = None,
    missing: list[str] | None = None,
    db_reachable=tcp_reachable,
) -> Plan:
    """Decide every step without running anything."""
    plan = Plan()
    child_env = {"USE_MYSQL": "0"} if args.sqlite else {}
    manage = [python, str(base / "manage.py")]

    if missing:
        plan.steps.append(Step(
            f"Install the Python packages ({', '.join(missing)} missing)",
            [python, "-m", "pip", "install", "-r", str(base / "requirements.txt")],
        ))

    # -- front end ------------------------------------------------------------
    bundle_missing, sources_newer = frontend_is_stale(base)
    frontend = base / "frontend"
    if args.skip_build:
        plan.notes.append("Front end: --skip-build, using static/spa/dist as it is.")
    elif sources_newer and npm:
        if node_modules_stale(base):
            plan.steps.append(Step("Install the front-end packages (npm ci)", [npm, "ci"], cwd=frontend))
        plan.steps.append(Step("Build the front end (npm run build)", [npm, "run", "build"], cwd=frontend))
    elif bundle_missing:
        plan.error = (
            "static/spa/dist/index.html is missing and npm is not installed.\n"
            "Install Node.js 20+ (https://nodejs.org) and run this again, or restore the "
            "committed bundle with `git checkout -- static/spa/dist`."
        )
        return plan
    elif sources_newer:
        plan.notes.append(
            "Front end: frontend/ has changes newer than the built bundle, but npm is not "
            "installed - serving the committed static/spa/dist (install Node 20+ to rebuild)."
        )
    else:
        plan.notes.append("Front end: the built bundle is up to date (Node not needed).")

    # -- database -------------------------------------------------------------
    if args.sqlite:
        plan.notes.append("Database: SQLite (db.sqlite3) because of --sqlite - for a quick look only.")
    elif uses_mysql(env):
        host = env.get("DB_HOST", "127.0.0.1") or "127.0.0.1"
        port = int(env.get("DB_PORT", "3306") or 3306)
        if not db_reachable(host, port):
            plan.error = MYSQL_HELP.format(host=host, port=port)
            return plan
        plan.notes.append(f"Database: MySQL at {host}:{port} ({env.get('DB_NAME')}).")
    else:
        plan.notes.append("Database: SQLite (USE_MYSQL is off or DB_NAME is empty in .env).")

    plan.steps.append(Step("Apply database migrations", [*manage, "migrate", "--noinput"], env=child_env))
    if debug_on(env):
        plan.steps.append(Step("Create the demo student account", [*manage, "ensure_demo_user"], env=child_env))
    else:
        plan.notes.append("DJANGO_DEBUG is off: no demo account (sign up in the app instead).")
    plan.steps.append(Step(
        f"Start the development server on http://{args.host}:{args.port}/",
        [*manage, "runserver", f"{args.host}:{args.port}"],
        env=child_env,
    ))
    return plan


def print_plan(plan: Plan) -> None:
    for note in plan.notes:
        print(f"[studymate] {note}")
    for number, step in enumerate(plan.steps, 1):
        where = os.path.relpath(step.cwd, BASE_DIR)
        prefix = "".join(f"{k}={v} " for k, v in step.env.items())
        suffix = "" if where == "." else f"   (in {where})"
        print(f"  {number}. {step.label}\n     $ {prefix}{' '.join(step.cmd)}{suffix}")


def execute(plan: Plan) -> int:
    for step in plan.steps:
        print(f"[studymate] {step.label}...")
        child = {**os.environ, **step.env}
        try:
            code = subprocess.run(step.cmd, cwd=step.cwd, env=child).returncode
        except KeyboardInterrupt:
            print("\n[studymate] Stopped.")
            return 0
        if code != 0:
            print(f"[studymate] '{step.label}' failed (exit {code}).", file=sys.stderr)
            return code
        if step.label.startswith("Create the demo"):
            print("[studymate] Sign in as demo / studymate123")
    return 0


def parse_args(argv=None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Start StudyMate locally (development only).")
    parser.add_argument("--sqlite", action="store_true", help="Use a throwaway SQLite database instead of MySQL.")
    parser.add_argument("--dry-run", action="store_true", help="Print the plan and exit without changing anything.")
    parser.add_argument("--skip-build", action="store_true", help="Never rebuild the front end.")
    parser.add_argument("--host", default="127.0.0.1",
                        help="Address to listen on (default 127.0.0.1; 0.0.0.0 exposes it on your network).")
    parser.add_argument("--port", type=int, default=8000)
    return parser.parse_args(argv)


def main(argv=None) -> int:
    args = parse_args(argv)
    # Keep our lines in order with the child processes' output when piped.
    sys.stdout.reconfigure(line_buffering=True)
    if sys.version_info < MIN_PYTHON:
        print(f"[studymate] Python {'.'.join(map(str, MIN_PYTHON))}+ is required "
              f"(this is {sys.version.split()[0]}).", file=sys.stderr)
        return 1
    print("=" * 60 + "\n  StudyMate AI - local start" + (" (dry run)" if args.dry_run else "") + "\n" + "=" * 60)

    env_path, example = BASE_DIR / ".env", BASE_DIR / ".env.example"
    if not env_path.exists() and example.exists():
        if args.dry_run:
            print("[studymate] Would create .env from .env.example.")
        else:
            shutil.copyfile(example, env_path)
            print("[studymate] Created .env from .env.example - set DB_PASSWORD (and GEMINI_API_KEY) in it.")
    env = effective_env(read_env_file(env_path if env_path.exists() else example), os.environ)

    plan = build_plan(args, env, npm=shutil.which("npm"), missing=missing_modules())
    if plan.error:
        for note in plan.notes:
            print(f"[studymate] {note}")
        sys.stdout.flush()
        print(f"\n{plan.error}", file=sys.stderr)
        return 2
    if args.dry_run:
        print_plan(plan)
        return 0
    for note in plan.notes:
        print(f"[studymate] {note}")
    return execute(plan)


if __name__ == "__main__":
    sys.exit(main())
