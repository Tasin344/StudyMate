"""Deployment artefacts: the container entry point, docker-compose.yml, run.py.

Docker itself is not needed: the entry point is a POSIX shell script run
with a fake ``python`` on PATH, the compose file is checked as data, and
run.py's decisions come from its pure ``build_plan``.
"""

from __future__ import annotations

import importlib.util
import io
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import yaml
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import SimpleTestCase, TestCase
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
ENTRYPOINT = ROOT / "deploy" / "docker" / "entrypoint.sh"


class EntrypointTests(SimpleTestCase):
    def run_entrypoint(self, *args: str, db_up: bool = True, **env: str) -> subprocess.CompletedProcess:
        """Run the script with a fake ``python`` that logs its argv."""
        tmp = Path(tempfile.mkdtemp(prefix="sm-entrypoint-"))
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        log = tmp / "calls.log"
        fake = tmp / "python"
        fake.write_text(
            "#!/bin/sh\n"
            f'echo "python $*" >> "{log}"\n'
            # `manage.py check --database default` is the database probe.
            f'case "$*" in *"check --database"*) exit {0 if db_up else 1};; esac\n'
            "exit 0\n"
        )
        fake.chmod(0o755)
        result = subprocess.run(
            ["sh", str(ENTRYPOINT), *args],
            env={"PATH": f"{tmp}:/usr/bin:/bin", "DB_WAIT_SECONDS": "0", **env},
            capture_output=True, text=True, timeout=30,
        )
        result.calls = log.read_text().splitlines() if log.exists() else []
        return result

    def test_script_is_executable_and_valid_sh(self):
        self.assertTrue(os.access(ENTRYPOINT, os.X_OK))
        subprocess.run(["sh", "-n", str(ENTRYPOINT)], check=True)

    def test_migrate_waits_for_the_database_then_migrates(self):
        result = self.run_entrypoint("migrate")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.calls, [
            "python manage.py check --database default",
            "python manage.py migrate --noinput",
        ])

    def test_migrate_gives_up_when_the_database_never_comes(self):
        result = self.run_entrypoint("migrate", db_up=False, DB_WAIT_TRIES="3")
        self.assertEqual(result.returncode, 1)
        self.assertIn("giving up", result.stderr)
        self.assertNotIn("python manage.py migrate --noinput", result.calls)

    def test_other_commands_run_as_given_without_migrating(self):
        result = self.run_entrypoint("echo", "serving")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "serving")
        self.assertEqual(result.calls, [])

    def test_migrate_on_start_for_single_container_runs(self):
        result = self.run_entrypoint("echo", "serving", MIGRATE_ON_START="1")
        self.assertEqual(result.stdout.strip(), "serving")
        self.assertIn("python manage.py migrate --noinput", result.calls)


class ComposeFileTests(SimpleTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.compose = yaml.safe_load((ROOT / "docker-compose.yml").read_text())
        cls.services = cls.compose["services"]

    def test_expected_services(self):
        self.assertEqual(
            set(self.services), {"db", "redis", "migrate", "web", "worker", "beat", "backup"}
        )
        self.assertEqual(self.services["db"]["image"], "mysql:8.0")
        self.assertIn("--character-set-server=utf8mb4", self.services["db"]["command"])

    def test_only_the_one_shot_service_migrates(self):
        self.assertEqual(self.services["migrate"]["command"], ["migrate"])
        self.assertEqual(self.services["migrate"]["restart"], "no")
        for name in ("web", "worker", "beat", "backup"):
            with self.subTest(service=name):
                deps = self.services[name]["depends_on"]
                self.assertEqual(deps["migrate"]["condition"], "service_completed_successfully")
                self.assertNotIn("migrate", " ".join(map(str, self.services[name].get("command") or [])))
                self.assertNotEqual(self.services[name]["environment"].get("MIGRATE_ON_START"), "1")

    def test_long_running_services_have_health_checks(self):
        for name in ("db", "redis", "web", "worker"):
            with self.subTest(service=name):
                self.assertIn("test", self.services[name]["healthcheck"])
        for name in ("migrate", "beat", "backup"):
            with self.subTest(service=name):
                self.assertTrue(self.services[name]["healthcheck"]["disable"])

    def test_site_url_and_secrets_are_required(self):
        env = self.services["web"]["environment"]
        for key in ("SITE_URL", "DJANGO_SECRET_KEY", "DB_PASSWORD"):
            with self.subTest(key=key):
                self.assertRegex(env[key], r"^\$\{" + key + r":\?")
        self.assertEqual(env["DJANGO_DEBUG"], "0")

    def test_backup_service_writes_to_its_volume(self):
        backup = self.services["backup"]
        self.assertIn("python manage.py backup_all", " ".join(backup["command"]))
        self.assertIn("backups:/app/backups", backup["volumes"])
        self.assertEqual(backup["environment"]["BACKUP_DIR"], "/app/backups")
        # Same data volumes as the web container, so the archive is complete.
        for volume in self.services["web"]["volumes"]:
            self.assertIn(volume, backup["volumes"])

    def test_dockerignore_keeps_secrets_and_data_out_of_the_image(self):
        ignored = (ROOT / ".dockerignore").read_text().split()
        for pattern in (".env", "node_modules", ".venv", "media", "private_uploads",
                        "backups", ".chroma_test*", ".uploads_test*", "chroma_data"):
            with self.subTest(pattern=pattern):
                self.assertIn(pattern, ignored)


def load_run_py():
    spec = importlib.util.spec_from_file_location("studymate_run_script", ROOT / "run.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # dataclasses resolve their module by name
    spec.loader.exec_module(module)
    return module


class RunScriptTests(SimpleTestCase):
    """run.py: front-end rebuild, MySQL reachability, demo user - decided without side effects."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.script = load_run_py()

    def setUp(self):
        self.base = Path(tempfile.mkdtemp(prefix="sm-run-"))
        self.addCleanup(shutil.rmtree, self.base, ignore_errors=True)
        (self.base / "frontend" / "src").mkdir(parents=True)
        (self.base / "static" / "spa" / "dist").mkdir(parents=True)
        self.src = self.base / "frontend" / "src" / "App.jsx"
        self.src.write_text("export default 1")
        (self.base / "frontend" / "package-lock.json").write_text("{}")
        self.index = self.base / "static" / "spa" / "dist" / "index.html"
        self.index.write_text("<html></html>")
        self.env = {"DJANGO_DEBUG": "1", "USE_MYSQL": "1", "DB_NAME": "studymate",
                    "DB_HOST": "127.0.0.1", "DB_PORT": "3307"}
        self.age(self.src, 3600)  # built after the last source change

    @staticmethod
    def age(path: Path, seconds: float):
        stamp = time.time() - seconds
        os.utime(path, (stamp, stamp))

    def plan(self, *argv, env=None, npm=None, db_up=True, missing=()):
        args = self.script.parse_args(list(argv))
        self.probed = []

        def probe(host, port):
            self.probed.append((host, port))
            return db_up

        return self.script.build_plan(args, self.env if env is None else env, base=self.base,
                                   python="py", npm=npm, missing=list(missing), db_reachable=probe)

    @staticmethod
    def commands(plan):
        return [" ".join(step.cmd) for step in plan.steps]

    def test_up_to_date_bundle_needs_no_node(self):
        plan = self.plan()
        self.assertEqual(plan.error, "")
        self.assertFalse(any("npm" in c for c in self.commands(plan)))
        self.assertIn("up to date", " ".join(plan.notes))
        self.assertEqual(self.probed, [("127.0.0.1", 3307)])

    def test_newer_sources_with_npm_run_ci_and_build(self):
        self.age(self.index, 3600)
        os.utime(self.src)
        plan = self.plan(npm="/usr/bin/npm")
        self.assertEqual(self.commands(plan)[:2], ["/usr/bin/npm ci", "/usr/bin/npm run build"])
        self.assertEqual(plan.steps[0].cwd, self.base / "frontend")

    def test_fresh_node_modules_skip_npm_ci(self):
        self.age(self.index, 3600)
        os.utime(self.src)
        marker = self.base / "frontend" / "node_modules" / ".package-lock.json"
        marker.parent.mkdir()
        marker.write_text("{}")
        self.age(self.base / "frontend" / "package-lock.json", 7200)
        plan = self.plan(npm="npm")
        self.assertEqual([c for c in self.commands(plan) if c.startswith("npm")], ["npm run build"])

    def test_newer_sources_without_npm_serve_the_committed_bundle(self):
        self.age(self.index, 3600)
        os.utime(self.src)
        plan = self.plan(npm=None)
        self.assertEqual(plan.error, "")
        self.assertFalse(any("npm" in c for c in self.commands(plan)))
        self.assertIn("npm is not installed", " ".join(plan.notes))

    def test_checkout_jitter_does_not_trigger_a_build(self):
        stamp = time.time()
        os.utime(self.index, (stamp, stamp))
        os.utime(self.src, (stamp + 1, stamp + 1))  # within MTIME_TOLERANCE
        self.assertFalse(any("npm" in c for c in self.commands(self.plan(npm="npm"))))

    def test_missing_bundle_without_npm_is_an_error(self):
        self.index.unlink()
        plan = self.plan(npm=None)
        self.assertIn("Node.js", plan.error)
        self.assertEqual(plan.steps, [])

    def test_unreachable_mysql_explains_how_to_start_it(self):
        plan = self.plan(db_up=False)
        for text in ("127.0.0.1:3307", "Windows", "systemctl", "python run.py --sqlite"):
            self.assertIn(text, plan.error)
        self.assertEqual(plan.steps, [])

    def test_sqlite_flag_skips_the_probe_and_switches_every_command(self):
        plan = self.plan("--sqlite", db_up=False)
        self.assertEqual(plan.error, "")
        self.assertEqual(self.probed, [])
        self.assertTrue(all(step.env == {"USE_MYSQL": "0"} for step in plan.steps))

    def test_demo_user_only_in_debug_and_never_a_superuser(self):
        plan = self.plan()
        commands = self.commands(plan)
        self.assertEqual(commands, [
            "py " + str(self.base / "manage.py") + " migrate --noinput",
            "py " + str(self.base / "manage.py") + " ensure_demo_user",
            "py " + str(self.base / "manage.py") + " runserver 127.0.0.1:8000",
        ])
        self.assertFalse(any("createsuperuser" in c for c in commands))
        prod = self.plan(env={**self.env, "DJANGO_DEBUG": "0"})
        self.assertFalse(any("ensure_demo_user" in c for c in self.commands(prod)))

    def test_missing_packages_are_installed_first(self):
        plan = self.plan(missing=["django"])
        self.assertIn("pip install -r", self.commands(plan)[0])

    def test_env_file_parsing_and_precedence(self):
        path = self.base / ".env"
        path.write_text('# comment\nDB_NAME="studymate"\nexport USE_MYSQL=1\nEMPTY=\n')
        values = self.script.read_env_file(path)
        self.assertEqual(values, {"DB_NAME": "studymate", "USE_MYSQL": "1", "EMPTY": ""})
        merged = self.script.effective_env(values, {"USE_MYSQL": "0"})
        self.assertFalse(self.script.uses_mysql(merged))

    def test_dry_run_prints_the_plan_and_changes_nothing(self):
        result = subprocess.run(
            [sys.executable, str(ROOT / "run.py"), "--dry-run", "--sqlite", "--skip-build"],
            capture_output=True, text=True, timeout=60, cwd=ROOT,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("(dry run)", result.stdout)
        self.assertIn("USE_MYSQL=0", result.stdout)
        self.assertIn("migrate --noinput", result.stdout)
        self.assertIn("runserver 127.0.0.1:8000", result.stdout)


class SeedLoadTestTests(TestCase):
    """manage.py seed_loadtest: password from the environment, production guard, clean delete."""

    def test_refuses_without_a_password_and_with_debug_off(self):
        with mock.patch.dict(os.environ, {"LOADTEST_PASSWORD": ""}):
            with self.assertRaisesRegex(CommandError, "LOADTEST_PASSWORD"):
                call_command("seed_loadtest", "--users", "1", "--force", stdout=io.StringIO())
        with self.assertRaisesRegex(CommandError, "DEBUG off"):  # tests run with DEBUG=False
            call_command("seed_loadtest", "--users", "1", stdout=io.StringIO())

    def test_seeds_students_with_study_data_and_deletes_only_them(self):
        from apps.courses.models import Course
        from apps.documents.models import Document
        from apps.planner.models import Deadline, PersonalTask
        from apps.quizzes.models import Quiz

        User = get_user_model()
        bystander = User.objects.create_user("loadtest_fan", email="fan@example.com", password="x" * 16)
        with mock.patch.dict(os.environ, {"LOADTEST_PASSWORD": "a-long-test-password"}), \
                mock.patch("apps.documents.tasks.process_document_task.apply") as process:
            call_command("seed_loadtest", "--users", "2", "--force", stdout=io.StringIO())
            call_command("seed_loadtest", "--users", "2", "--force", stdout=io.StringIO())  # idempotent
        students = User.objects.filter(email__endswith="@loadtest.invalid")
        self.assertEqual(sorted(students.values_list("username", flat=True)), ["loadtest_001", "loadtest_002"])
        self.assertEqual(process.call_count, 2)
        student = students.get(username="loadtest_001")
        self.assertTrue(student.check_password("a-long-test-password"))
        self.assertFalse(student.is_staff or student.is_superuser)
        self.assertEqual(Course.objects.filter(owner=student).count(), 1)
        self.assertEqual(Document.objects.filter(owner=student).count(), 1)
        self.assertEqual(Quiz.objects.get(user=student).questions.count(), 5)
        self.assertEqual(Deadline.objects.filter(user=student).count(), 2)
        self.assertEqual(PersonalTask.objects.filter(user=student).count(), 3)

        out = io.StringIO()
        call_command("seed_loadtest", "--delete", "--force", stdout=out)
        self.assertIn("Deleted 2", out.getvalue())
        self.assertFalse(students.exists())
        self.assertTrue(User.objects.filter(pk=bystander.pk).exists())
