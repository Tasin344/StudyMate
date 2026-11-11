"""Management command: gate a CI build on an evaluation report."""
from __future__ import annotations

import json
import sys
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError


class Command(BaseCommand):
    help = "Fail the build when an evaluation report regresses beyond tolerance."

    def add_arguments(self, parser):
        parser.add_argument("--report", required=True)
        parser.add_argument("--baseline", required=True)

    def handle(self, *args, **options):
        report_path = Path(options["report"])
        baseline_path = Path(options["baseline"])
        try:
            report = json.loads(report_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise CommandError(f"Could not read report {report_path}: {exc}")
        try:
            baseline = json.loads(baseline_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise CommandError(f"Could not read baseline {baseline_path}: {exc}")

        rag = report.get("rag", {})
        base = baseline.get("rag", baseline)

        failures = []

        # Fabrication is never acceptable.
        if rag.get("fabrication_count", 0) > 0:
            failures.append(
                f"fabrication_count={rag.get('fabrication_count')} > 0"
            )

        # Contract score must not drop more than 0.02.
        base_score = base.get("contract_score", 0.0)
        if rag.get("contract_score", 0.0) < base_score - 0.02:
            failures.append(
                f"contract_score {rag.get('contract_score')} < "
                f"{base_score - 0.02}"
            )

        # Refusal accuracy must not drop more than 0.02.
        base_refusal = base.get("refusal_accuracy", 0.0)
        if rag.get("refusal_accuracy", 0.0) < base_refusal - 0.02:
            failures.append(
                f"refusal_accuracy {rag.get('refusal_accuracy')} < "
                f"{base_refusal - 0.02}"
            )

        # False refusal rate must not rise more than 0.02.
        base_false = base.get("false_refusal_rate", 0.0)
        if rag.get("false_refusal_rate", 0.0) > base_false + 0.02:
            failures.append(
                f"false_refusal_rate {rag.get('false_refusal_rate')} > "
                f"{base_false + 0.02}"
            )

        if failures:
            for f in failures:
                self.stderr.write(self.style.ERROR(f"FAIL: {f}"))
            sys.exit(1)

        self.stdout.write(self.style.SUCCESS("Evaluation gate passed."))