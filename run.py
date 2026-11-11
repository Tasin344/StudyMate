#!/usr/bin/env python
"""StudyMate AI - One-command startup script.

Usage:
    python run.py

This script (development only):
  1. Installs dependencies (if not already installed)
  2. Creates .env from .env.example (if missing)
  3. Runs database migrations
  4. Creates the demo student account (demo/studymate123) - DEBUG only
  5. Collects static files
  6. Starts the development server

For Windows users: double-click start.bat, or run `python run.py` in cmd/PowerShell.
Production deployments use Docker (see README "Deployment"), not this script.
"""
import os
import subprocess
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
MANAGE_PY = BASE_DIR / "manage.py"
REQUIREMENTS = BASE_DIR / "requirements.txt"


def run(cmd, label=None, env=None):
    if label:
        print(f"[studymate] {label}...")
    merged = os.environ.copy()
    if env:
        merged.update(env)
    merged.setdefault("DJANGO_SETTINGS_MODULE", "studymate.settings")
    merged.setdefault("PYTHONPATH", str(BASE_DIR))
    if str(BASE_DIR) not in merged["PYTHONPATH"].split(os.pathsep):
        merged["PYTHONPATH"] = str(BASE_DIR) + os.pathsep + merged["PYTHONPATH"]
    result = subprocess.run(cmd, cwd=str(BASE_DIR), env=merged)
    if result.returncode != 0:
        print(f"[studymate] WARNING: command exited with code {result.returncode}: {' '.join(cmd)}")
    return result.returncode


def main():
    print("=" * 60)
    print("  StudyMate AI - Starting up")
    print("=" * 60)

    # 1. Install dependencies
    if REQUIREMENTS.exists():
        print("[studymate] Checking dependencies...")
        run([sys.executable, "-m", "pip", "install", "-r", str(REQUIREMENTS), "-q"],
            label="Installing dependencies")

    # 2. Create .env if missing
    env_path = BASE_DIR / ".env"
    example_path = BASE_DIR / ".env.example"
    if not env_path.exists() and example_path.exists():
        import shutil
        shutil.copyfile(example_path, env_path)
        print("[studymate] Created .env from .env.example")

    # 3. Run migrations
    run([sys.executable, str(MANAGE_PY), "migrate", "--noinput"], label="Running migrations")

    # 4. Create the demo student account (the command refuses unless DEBUG is on)
    run([sys.executable, str(MANAGE_PY), "ensure_demo_user"], label="Ensuring demo account")

    # 5. Collect static files
    run([sys.executable, str(MANAGE_PY), "collectstatic", "--noinput"], label="Collecting static files")

    # 6. Start server
    print()
    print("=" * 60)
    print("  StudyMate is ready!")
    print("  Open http://127.0.0.1:8000/ in your browser")
    print("  Login: demo / studymate123")
    print("=" * 60)
    print()
    run([sys.executable, str(MANAGE_PY), "runserver", "0.0.0.0:8000"], label="Starting server")


if __name__ == "__main__":
    main()
