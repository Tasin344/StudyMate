"""Seed the showcase course and student used in the live demo.

Usage::

    SHOWCASE_PASSWORD=... python manage.py seed_showcase [--reset] [--use-model] [--username showcase]

Creates (or updates) the student ``showcase`` (email-verified, terms
accepted, onboarding dismissed) with the course "BIO 101 - Photosynthesis":
three slide decks rendered to PDF, revision notes and a Bangla handout, all
processed through the normal upload pipeline; the concept map; and ten days
of study history (three quizzes, two flashcard sessions, three tutor chats)
that make the root-cause card, the map colours and "Focus next" meaningful
from the first click.  See ``apps/learner/showcase/seed.py`` for the story.

* The password comes from ``SHOWCASE_PASSWORD``; without it the account gets
  an unusable password (log in by minting a session, see docs/demo-script.md).
* By default everything runs on the deterministic local AI provider, so no
  free-model quota is spent and every run gives the same map; ``--use-model``
  uses the configured provider (OpenRouter/Gemini) instead.
* Idempotent: a second run keeps the course, documents and history, re-embeds
  any document whose vectors are missing from the vector store and rebuilds the
  concept map; ``--reset`` deletes the course and builds it again.
* Refuses to run unless ``DEBUG`` is on or ``SHOWCASE_ALLOW=1`` is set.
"""

from __future__ import annotations

import os

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from apps.accounts.services import record_email_verification
from apps.learner.showcase import COURSE_CODE, COURSE_TITLE
from apps.learner.showcase.seed import seed

SHOWCASE_USERNAME = "showcase"
SHOWCASE_FULL_NAME = "Nusrat Jahan"


class Command(BaseCommand):
    help = "Create the showcase student and the BIO 101 photosynthesis course with a study history (DEBUG only)."

    def add_arguments(self, parser):
        parser.add_argument("--reset", action="store_true", help="Delete the showcase course and build it again.")
        parser.add_argument("--use-model", action="store_true",
                            help="Process with the configured AI provider instead of the local one (spends quota).")
        parser.add_argument("--username", default=SHOWCASE_USERNAME, help="Account to seed (default: showcase).")
        parser.add_argument("--no-extras", action="store_true",
                            help="Skip the demo planner items and the classmates on the leaderboard.")

    def handle(self, *args, **options):
        if not (settings.DEBUG or os.environ.get("SHOWCASE_ALLOW") == "1"):
            raise CommandError("Refusing to seed demo data: set DEBUG or SHOWCASE_ALLOW=1.")
        user = self._ensure_user(options["username"])
        # Printed so a seed against the wrong database or vector store (an
        # environment file sourced for another server) is noticed at once.
        self.stdout.write(f"Database {settings.DATABASES['default']['NAME']}, vector store {settings.CHROMA_DIR}.")
        result = seed(user, reset=options["reset"], use_model=options["use_model"], log=self.stdout.write)
        not_ready = [title for title, state in result.documents.items() if state != "ready"]
        if not_ready:
            raise CommandError(f"Some documents were not processed: {', '.join(not_ready)}.")
        if not options["no_extras"]:
            from apps.learner.showcase.extras import ensure_extras

            ensure_extras(user, result.course, log=self.stdout.write)
        self.stdout.write(self.style.SUCCESS(
            f"{COURSE_CODE} - {COURSE_TITLE} for '{user.username}': {len(result.documents)} documents, "
            f"{result.concepts} concepts, {result.edges} prerequisite edges, history {result.history}."
        ))

    def _ensure_user(self, username: str):
        password = (os.environ.get("SHOWCASE_PASSWORD") or "").strip()
        User = get_user_model()
        with transaction.atomic():
            user, created = User.objects.get_or_create(
                username=username,
                defaults={"email": f"{username}@showcase.studymate.test", "full_name": SHOWCASE_FULL_NAME},
            )
            if password:
                user.set_password(password)
            elif created or not user.has_usable_password():
                user.set_unusable_password()
            user.is_active = True
            user.is_staff = user.is_superuser = False
            now = timezone.now()
            user.terms_accepted_at = user.terms_accepted_at or now
            user.onboarding_dismissed_at = user.onboarding_dismissed_at or now
            user.institution = user.institution or "BUBT"
            user.save()
        record_email_verification(user)
        state = "password from SHOWCASE_PASSWORD" if user.has_usable_password() else "no password (mint a session)"
        self.stdout.write(f"{'Created' if created else 'Updated'} user '{username}' ({state}).")
        return user
