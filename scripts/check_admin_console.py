"""Check that the admin console renders and that it stays closed.

The admin console is the only page of StudyMate that reads the whole
platform, so it is the one page that has to be proved closed to the
students.  This script renders it against a throw-away database and
reports what it found.

It creates its own database and its own vector store, so it never touches
the development data:

    python scripts/check_admin_console.py
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "studymate.settings")

import django  # noqa: E402  - the path has to be set up first

django.setup()

from django.contrib.auth import get_user_model  # noqa: E402
from django.test import Client  # noqa: E402
from django.test.runner import DiscoverRunner  # noqa: E402
from django.test.utils import (  # noqa: E402
    setup_test_environment,
    teardown_test_environment,
)
from django.urls import reverse  # noqa: E402

#: The parts of the console the check insists on.
EXPECTED_SECTIONS = (
    "Platform console",
    "Document pipeline",
    "System health",
    "Grounded answers",
    "Busiest courses",
    "Most active students",
    "Newest students",
    "Manage records",
)

User = get_user_model()


def main() -> int:
    setup_test_environment()
    runner = DiscoverRunner(verbosity=0, interactive=False)
    old_config = runner.setup_databases()

    problems: list[str] = []

    try:
        admin = User.objects.create_user(
            username="console-admin",
            email="console-admin@test.invalid",
            password="StrongPass123!",
            role=User.Role.ADMIN,
        )
        student = User.objects.create_user(
            username="console-student",
            email="console-student@test.invalid",
            password="StrongPass123!",
        )

        address = reverse("dashboard:admin-console")

        client = Client()
        client.force_login(admin)
        response = client.get(address)
        body = response.content.decode("utf-8", "replace")

        print(f"GET {address} as an administrator: {response.status_code}")
        if response.status_code != 200:
            problems.append(
                "the console did not answer 200 for an administrator"
            )
        else:
            for section in EXPECTED_SECTIONS:
                present = section in body
                print(f"  {'ok  ' if present else 'MISS'}  {section}")
                if not present:
                    problems.append(f"the console is missing the section {section!r}")

        client = Client()
        client.force_login(student)
        response = client.get(address)
        print(f"GET {address} as a student: {response.status_code} -> {response.get('Location')}")
        if response.status_code != 302:
            problems.append("a student was not redirected away from the console")
        elif response["Location"] != reverse("dashboard:home"):
            problems.append("a student was not redirected to their own dashboard")

        client = Client()
        response = client.get(address)
        print(f"GET {address} signed out: {response.status_code}")
        if response.status_code != 302:
            problems.append("a signed-out visitor was not redirected")
    finally:
        runner.teardown_databases(old_config)
        teardown_test_environment()

    if problems:
        print("\nThe check found problems:")
        for problem in problems:
            print(f"  - {problem}")
        return 1

    print("\nThe admin console renders for an administrator and is closed to everybody else.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
