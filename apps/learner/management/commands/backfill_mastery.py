"""Replay existing study history into the learner model.

    manage.py backfill_mastery --course <id>
    manage.py backfill_mastery --all

Turns quiz answers (and offline flashcard reviews that still have a receipt)
that are not yet in the mastery event log into events, then recomputes every
student's mastery from the log.  Safe to run again: answers already in the
log are skipped.  Courses without a concept map are skipped (build one first
with ``build_concept_map``).
"""

from __future__ import annotations

import uuid

from django.core.management.base import BaseCommand, CommandError

from apps.courses.models import Course
from apps.learner.services import backfill


class Command(BaseCommand):
    help = "Replay quiz answers and flashcard reviews into mastery events (--course <id> or --all)."

    def add_arguments(self, parser):
        target = parser.add_mutually_exclusive_group()
        target.add_argument("--course", help="Id of the course.")
        target.add_argument("--all", action="store_true", help="Every course with a concept map.")

    def handle(self, *args, **options):
        if options["course"]:
            try:
                courses = [Course.objects.get(pk=uuid.UUID(options["course"]))]
            except (ValueError, Course.DoesNotExist) as exc:
                raise CommandError(f"No course with id {options['course']}.") from exc
        elif options["all"]:
            courses = list(Course.objects.filter(concepts__isnull=False).distinct().order_by("code", "pk"))
        else:
            raise CommandError("Give --course <id> or --all.")
        total = 0
        for course in courses:
            result = backfill(course)
            total += result["events"]
            self.stdout.write(f"{course.code or course.title} ({course.pk}): {result['events']} new events, "
                              f"{result['users']} student(s) replayed")
        self.stdout.write(self.style.SUCCESS(f"Backfilled {total} event(s) in {len(courses)} course(s)."))
