"""Build (or rebuild) the concept map of one course or of every course.

    manage.py build_concept_map --course <id>
    manage.py build_concept_map --all [--refresh]

Runs inline.  ``--refresh`` asks the language model again for documents whose
cached extraction came from the heuristic fallback.
"""

from __future__ import annotations

import uuid

from django.core.management.base import BaseCommand, CommandError

from apps.courses.models import Course
from apps.learner.extraction import build_concept_map


class Command(BaseCommand):
    help = "Build the concept map of a course (--course <id>) or of every course (--all)."

    def add_arguments(self, parser):
        target = parser.add_mutually_exclusive_group()
        target.add_argument("--course", help="Id of the course.")
        target.add_argument("--all", action="store_true", help="Every course that has processed documents.")
        parser.add_argument("--refresh", action="store_true",
                            help="Retry the language model for documents extracted by the heuristic.")

    def handle(self, *args, **options):
        if options["course"]:
            try:
                courses = [Course.objects.get(pk=uuid.UUID(options["course"]))]
            except (ValueError, Course.DoesNotExist) as exc:
                raise CommandError(f"No course with id {options['course']}.") from exc
        elif options["all"]:
            courses = list(Course.objects.filter(documents__status="ready").distinct().order_by("code", "pk"))
        else:
            raise CommandError("Give --course <id> or --all.")

        for course in courses:
            result = build_concept_map(course, refresh=options["refresh"])
            self.stdout.write(
                f"{course.code or course.title} ({course.pk}): {result.concepts} concepts, {result.edges} edges, "
                f"method {result.method or '-'}, {result.documents} documents, "
                f"linked {result.linked.get('questions', 0)} questions / {result.linked.get('flashcards', 0)} cards"
            )
        self.stdout.write(self.style.SUCCESS(f"Built {len(courses)} concept map(s)."))
