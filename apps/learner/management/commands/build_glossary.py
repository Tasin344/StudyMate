"""Write the bilingual glossary cards of one course on demand.

    manage.py build_glossary --course <id> --dry-run      # how many model calls it would take
    manage.py build_glossary --course <id> [--batch 30]   # write the missing/outdated cards
    manage.py build_glossary --course <id> --force        # rewrite every card

The cards are normally written in the background after a concept-map build;
this command is for writing them at a chosen moment (e.g. right after the
free model quota resets). Only concepts whose name or definition changed
since their card was written cost a model call; ``--dry-run`` makes none.
"""

from __future__ import annotations

import math
import uuid

from django.core.management.base import BaseCommand, CommandError

from apps.courses.models import Course
from apps.learner.glossary import _batch_size, build_glossary, stale_concepts


class Command(BaseCommand):
    help = "Write the bilingual (English-Bangla) glossary cards of a course (--course <id>)."

    def add_arguments(self, parser):
        parser.add_argument("--course", required=True, help="Id of the course.")
        parser.add_argument("--force", action="store_true", help="Rewrite every card, not only the outdated ones.")
        parser.add_argument("--batch", type=int, default=None,
                            help="Terms per model call (default: the BILINGUAL_GLOSSARY_BATCH setting).")
        parser.add_argument("--dry-run", action="store_true", help="Only report what would be written.")

    def handle(self, *args, **options):
        try:
            course = Course.objects.select_related("owner").get(pk=uuid.UUID(options["course"]))
        except (ValueError, Course.DoesNotExist) as exc:
            raise CommandError(f"No course with id {options['course']}.") from exc
        if options["batch"] is not None and options["batch"] < 1:
            raise CommandError("--batch must be at least 1.")
        size = options["batch"] or _batch_size()
        name = course.code or course.title
        if options["dry_run"]:
            concepts, stale = stale_concepts(course, force=options["force"])
            calls = math.ceil(len(stale) / size)
            self.stdout.write(f"{name} ({course.pk}): {len(stale)} of {len(concepts)} card(s) to write "
                              f"in {calls} model call(s) of up to {size} term(s).")
            return
        result = build_glossary(course, force=options["force"], batch_size=size)
        self.stdout.write(f"{name} ({course.pk}): {result['stale']} of {result['concepts']} card(s) outdated, "
                          f"{result['written']} card(s) written (method: {result['method']}).")
        if result["stale"] and not result["written"]:
            self.stdout.write(self.style.WARNING(
                "No card was written: no model is available (local provider, quota or BILINGUAL_GLOSSARY_LLM off) "
                "or the model's reply was unusable; see the log."))
