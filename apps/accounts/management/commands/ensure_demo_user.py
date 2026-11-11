"""Create the local demo account.  Development only."""

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError

DEMO_USERNAME = "demo"
DEMO_PASSWORD = "studymate123"
DEMO_EMAIL = "demo@studymate.local"


class Command(BaseCommand):
    help = (
        "Create the demo student account (demo / studymate123) if it does "
        "not exist.  Refuses to run unless DEBUG is on, and never creates a "
        "superuser - use 'createsuperuser' for admin access."
    )

    def handle(self, *args, **options):
        if not settings.DEBUG:
            raise CommandError(
                "Refusing to create the demo account with DEBUG off: it has "
                "a published password."
            )

        User = get_user_model()
        if User.objects.filter(username=DEMO_USERNAME).exists():
            self.stdout.write(f"Demo user '{DEMO_USERNAME}' already exists; skipping.")
            return

        User.objects.create_user(
            username=DEMO_USERNAME, email=DEMO_EMAIL, password=DEMO_PASSWORD
        )
        self.stdout.write(self.style.SUCCESS(f"Created demo user '{DEMO_USERNAME}'."))
