"""Analyse a classmate study and write its report (docs/evaluation/user-study.md).

    manage.py analyse_study --study <id>               the real study
    manage.py analyse_study --simulate 40 --seed 7     the whole pipeline on 40 simulated students

``--simulate`` creates the students, their courses and concept maps, enrols
them, answers both tests with a known true effect, analyses the result and
rolls everything back: only the report is written, and it is labelled
SIMULATED.
"""

from __future__ import annotations

import json
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.research import report, results, simulation
from apps.research.models import Study

DEFAULT_OUTPUT = Path(settings.BASE_DIR) / "docs" / "evaluation" / "user-study.md"


class Command(BaseCommand):
    help = "Analyse a classmate study (or a simulated one) and write docs/evaluation/user-study.md."

    def add_arguments(self, parser):
        parser.add_argument("--study", type=int, help="Id of the study to analyse.")
        parser.add_argument("--simulate", type=int, metavar="N", help="Run N simulated participants instead.")
        parser.add_argument("--seed", type=int, default=7, help="Seed of the simulation (default 7).")
        parser.add_argument("--effect", type=float, default=1.2,
                            help="True extra ability growth of the repair arm in logits (default 1.2).")
        parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT, help="Where to write the report.")
        parser.add_argument("--json", action="store_true", help="Also print the summary as JSON.")

    def handle(self, *args, **options):
        if bool(options["study"]) == bool(options["simulate"]):
            raise CommandError("Give exactly one of --study <id> or --simulate N.")
        if options["simulate"]:
            if options["simulate"] < 4:
                raise CommandError("Simulate at least 4 participants.")
            config = simulation.Settings(participants=options["simulate"], seed=options["seed"],
                                         effect=options["effect"])
            command = (f"manage.py analyse_study --simulate {config.participants} --seed {config.seed}"
                       f"{'' if config.effect == 1.2 else f' --effect {config.effect}'}")
            with transaction.atomic():
                study = simulation.simulate(config)
                summary = results.summary(study)
                text = report.render(study, summary, command=command, simulation=simulation.describe(config))
                transaction.set_rollback(True)
        else:
            study = Study.objects.filter(pk=options["study"]).first()
            if study is None:
                raise CommandError(f"There is no study {options['study']}.")
            summary = results.summary(study)
            text = report.render(study, summary, command=f"manage.py analyse_study --study {study.pk}")
        output: Path = options["output"]
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(text, encoding="utf-8")
        if options["json"]:
            self.stdout.write(json.dumps(summary, indent=2, default=str))
        comparison = summary["comparison"]
        line = f"Wrote {output}"
        if comparison and comparison["hedges_g"] is not None:
            line += (f" - gain difference {comparison['gain_difference']:.1f} points, "
                     f"Hedges' g {comparison['hedges_g']:.2f}")
        self.stdout.write(self.style.SUCCESS(line))
