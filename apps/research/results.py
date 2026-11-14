"""A study's data for staff: per-student rows, live aggregates and the anonymised export."""

from __future__ import annotations

import csv
import io

from django.conf import settings
from django.db.models import Count

from . import analysis, services
from .models import Enrollment, Study, StudyEvent

EXPORT_COLUMNS = [
    "participant", "arm", "stratum", "form_order", "consent_version", "status",
    "pre_score", "post_score", "gain", "normalised_gain", *analysis.EVENT_KINDS,
]


def rows_for(study: Study) -> list[dict]:
    """One row per enrolment: pseudonym, arm, stratum, scores, state and exposure counts."""
    enrollments = list(Enrollment.objects.filter(study=study).select_related("arm", "study").order_by("pk"))
    counts: dict = {}
    for row in (StudyEvent.objects.filter(enrollment__study=study)
                .values("enrollment_id", "kind").annotate(n=Count("pk"))):
        counts.setdefault(row["enrollment_id"], {})[row["kind"]] = row["n"]
    return [
        {
            "participant": services.participant_code(e),
            "arm": e.arm.key if e.arm_id else None,
            "stratum": e.stratum or None,
            "form_order": e.form_order,
            "consent_version": e.consent_version,
            "status": services.state(e),
            "pre": e.pre_score,
            "post": e.post_score,
            "withdrawn": e.withdrawn_at is not None,
            "events": counts.get(e.pk, {}),
        }
        for e in enrollments
    ]


def summary(study: Study, rows: list[dict] | None = None) -> dict:
    rows = rows_for(study) if rows is None else rows
    result = analysis.summarise(rows, resamples=int(settings.RESEARCH_BOOTSTRAP), seed=study.seed)
    statuses: dict = {}
    for row in rows:
        statuses[row["status"]] = statuses.get(row["status"], 0) + 1
    result["status_counts"] = statuses
    return result


def _fmt(value) -> str:
    return "" if value is None else (f"{value:.4f}".rstrip("0").rstrip(".") if isinstance(value, float) else str(value))


def export_csv(study: Study) -> str:
    """The anonymised data set: pseudonyms only - no names, emails, usernames or dates."""
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(EXPORT_COLUMNS)
    for row in rows_for(study):
        complete = row["pre"] is not None and row["post"] is not None
        gain = row["post"] - row["pre"] if complete else None
        writer.writerow([
            row["participant"], row["arm"] or "", row["stratum"] or "", row["form_order"], row["consent_version"],
            row["status"], _fmt(row["pre"]), _fmt(row["post"]), _fmt(gain),
            _fmt(analysis.hake(row["pre"], row["post"]) if complete else None),
            *[row["events"].get(kind, 0) for kind in analysis.EVENT_KINDS],
        ])
    return out.getvalue()
