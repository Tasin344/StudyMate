"""Create a local administrator account.

Usage::

    python manage.py seed_admin --username admin --email admin@studymate.test

The password is read from the first line of standard input, or from the
``ADMIN_PASSWORD`` environment variable.  It is never taken as a command
line argument, because a command line is visible to every other process on
the machine and ends up in the shell history.

The account is given the ``admin`` role and staff rights, which is what the
Django administration site needs.  It is created only if it does not
already exist; an existing account is updated and its password reset.
"""

from __future__ import annotations

import os
import sys

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError


class Command(BaseCommand):
    help = "Create or update a local administrator account."

    def add_arguments(self, parser):
        parser.add_argument("--username", default="admin")
        parser.add_argument("--email", default="admin@studymate.test")
        parser.add_argument("--full-name", default="Platform Admin")
        parser.add_argument(
            "--no-staff",
            action="store_true",
            help="Give the admin role but not Django staff rights.",
        )

    def handle(self, *args, **options):
        User = get_user_model()

        password = (os.getenv("ADMIN_PASSWORD") or "").strip()
        if not password and not sys.stdin.isatty():
            password = sys.stdin.readline().strip()
        if not password:
            raise CommandError(
                "No password given. Pipe it in (echo <password> | ...) or set "
                "ADMIN_PASSWORD in the environment."
            )
        if len(password) < 8:
            raise CommandError("The password must be at least 8 characters long.")

        username = options["username"]
        user, created = User.objects.get_or_create(
            username=username,
            defaults={
                "email": options["email"],
                "full_name": options["full_name"],
                "institution": "BUBT",
            },
        )
        user.email = options["email"]
        user.full_name = options["full_name"]
        user.role = User.Role.ADMIN
        user.is_staff = not options["no_staff"]
        user.is_superuser = user.is_staff
        user.set_password(password)
        user.save()

        self.stdout.write(
            self.style.SUCCESS(
                f"{'Created' if created else 'Updated'} {username!r} - role={user.role}, "
                f"staff={user.is_staff}, superuser={user.is_superuser}."
            )
        )
        self.stdout.write("Sign in at /accounts/login/ and /admin/.")
