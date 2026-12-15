#!/usr/bin/env python3
"""
start_studymate.py — Start StudyMate + XAMPP MySQL automatically.

What it does:
1. Starts XAMPP MySQL (port 3306) if not running — for phpMyAdmin access.
2. Starts StudyMate's MariaDB (port 3307), Redis (6379), Tor (9050).
3. Starts the Django dev server on http://127.0.0.1:8000/.
4. Prints status and waits until everything is healthy.

Usage:
    python3 start_studymate.py           # start everything, tail logs
    python3 start_studymate.py --no-xampp  # skip XAMPP MySQL
    python3 start_studymate.py --e2e     # also start e2e server on :8020
"""
import os
import sys
import time
import subprocess
import socket
from pathlib import Path

APP = Path("/home/tasin/Desktop/sdp/StudyMate")
DB_DIR = Path.home() / ".local/share/studymate-mysql"
LOGS = Path.home() / ".local/share/studymate-logs"
REDIS_DIR = Path.home() / ".local/share/studymate-redis"
XAMPP = Path("/opt/lampp")


def port_open(port: int) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.5):
            return True
    except OSError:
        return False


def wait_port(port: int, name: str, timeout: int = 30) -> bool:
    for _ in range(timeout):
        if port_open(port):
            print(f"  {name}: up (port {port})")
            return True
        time.sleep(1)
    print(f"  {name}: NOT UP after {timeout}s")
    return False


def run_bg(cmd: list[str], log: Path, cwd: Path | None = None, env: dict | None = None) -> subprocess.Popen:
    log.parent.mkdir(parents=True, exist_ok=True)
    fh = log.open("w")
    return subprocess.Popen(cmd, cwd=cwd, stdout=fh, stderr=subprocess.STDOUT, start_new_session=True, env=env)


def start_xampp_mysql() -> bool:
    """Start XAMPP MySQL via pkexec (requires password in GUI dialog)."""
    if port_open(3306):
        print("  XAMPP MySQL: already up (port 3306)")
        return True
    print("  Starting XAMPP MySQL… (pkexec dialog will appear)")
    try:
        subprocess.run(["pkexec", "/opt/lampp/lampp", "startmysql"],
                       check=True, timeout=60)
        if wait_port(3306, "XAMPP MySQL", 20):
            return True
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as e:
        print(f"  XAMPP MySQL failed: {e}")
    return False


def main():
    LOGS.mkdir(parents=True, exist_ok=True)
    REDIS_DIR.mkdir(parents=True, exist_ok=True)

    # Parse args
    no_xampp = "--no-xampp" in sys.argv
    e2e = "--e2e" in sys.argv

    print("=== Starting StudyMate ===")

    # 1. XAMPP MySQL (for phpMyAdmin)
    if not no_xampp:
        start_xampp_mysql()

    # 2. StudyMate MariaDB on 3307
    if not port_open(3307):
        openssl_cnf = DB_DIR / "openssl.cnf"
        env = os.environ.copy()
        if openssl_cnf.exists():
            env["OPENSSL_CONF"] = str(openssl_cnf)
        run_bg(["mariadbd", "--defaults-file", str(DB_DIR / "my.cnf")],
               LOGS / "mariadb.log", env=env)
    if not wait_port(3307, "MariaDB", 30):
        print("MariaDB failed to start. Check:", LOGS / "mariadb.log")
        sys.exit(1)

    # 3. Redis on 6379
    if not port_open(6379):
        run_bg(["redis-server", "--daemonize", "yes", "--bind", "127.0.0.1", "--dir", str(REDIS_DIR)],
               LOGS / "redis.log")
    wait_port(6379, "Redis", 10)

    # 4. Tor on 9050
    if not port_open(9050):
        run_bg(["tor"], LOGS / "tor.log")
    wait_port(9050, "Tor", 30)
    for _ in range(90):
        try:
            log = (LOGS / "tor.log").read_text()
            if "Bootstrapped 100%" in log:
                print("  Tor: bootstrapped 100%")
                break
        except OSError:
            pass
        time.sleep(2)

    # 5. Django dev server on 8000
    if not port_open(8000):
        run_bg([".venv/bin/python", "manage.py", "runserver", "127.0.0.1:8000"],
               LOGS / "runserver.log", cwd=APP)
    if not wait_port(8000, "Dev server (http://127.0.0.1:8000)", 60):
        print("Dev server failed. Check:", LOGS / "runserver.log")
        sys.exit(1)

    # 6. Health check
    for _ in range(30):
        try:
            import urllib.request
            with urllib.request.urlopen("http://127.0.0.1:8000/health/", timeout=5) as r:
                if r.status == 200:
                    print("  Health check: OK")
                    break
        except Exception:
            pass
        time.sleep(1)

    # 7. Optional E2E server on 8020
    if e2e:
        e2e_env = Path.home() / ".config/studymate/e2e.env"
        if not e2e_env.exists():
            print("E2E env missing:", e2e_env)
            sys.exit(1)
        if not port_open(8020):
            env = os.environ.copy()
            env.update(dict(line.strip().split("=", 1) for line in e2e_env.read_text().splitlines() if "=" in line))
            run_bg([".venv/bin/python", "manage.py", "runserver", "127.0.0.1:8020", "--noreload"],
                   LOGS / "e2e8020.log", cwd=APP, env=env)
        wait_port(8020, "E2E server (http://127.0.0.1:8020)", 60)

    print("\n=== All services running ===")
    print("  StudyMate:    http://127.0.0.1:8000/")
    print("  Admin login:  admin / Sm-Hyb2eqog6ggF5koo")
    print("  phpMyAdmin:   http://localhost/phpmyadmin/")
    print("  DB user:      studymate / (DB_PASSWORD from .env)")
    print("  Logs:         ~/.local/share/studymate-logs/")


if __name__ == "__main__":
    main()