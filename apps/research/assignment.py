"""Balanced random assignment within pre-test strata.

Students join one at a time, so the arms are balanced with *permuted blocks
within strata*: the stratum is the third of the score range the pre-test
falls in (below 1/3, 1/3 to 2/3, above 2/3 correct), and inside each stratum
every block of ``RESEARCH_BLOCK_SIZE`` consecutive students holds each arm
equally often in a random order.  The order of block ``b`` of stratum ``s``
is a shuffle seeded with ``"<study.seed>:<s>:<b>"``, so the whole allocation
sequence is fixed by the study's seed (stored on the study, see
docs/research/protocol.md) and can be reproduced by anyone who has it: a
student's arm depends only on the seed, their stratum and how many students
of that stratum were randomised before them.
"""

from __future__ import annotations

import random
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from .models import Arm, Enrollment, Study

#: Upper bounds (exclusive) of the low and middle strata, in percent correct.
LOW_BELOW = 100 / 3
MID_BELOW = 200 / 3


def stratum_for(score: float) -> str:
    if score < LOW_BELOW:
        return Enrollment.Stratum.LOW
    if score < MID_BELOW:
        return Enrollment.Stratum.MID
    return Enrollment.Stratum.HIGH


def block_size(arm_count: int) -> int:
    """The configured block size rounded up to a multiple of the number of arms."""
    size = max(int(settings.RESEARCH_BLOCK_SIZE), arm_count)
    return -(-size // arm_count) * arm_count


def block_order(seed: int, stratum: str, block: int, keys: list[str]) -> list[str]:
    """The arms of one permuted block, in allocation order."""
    keys = sorted(keys)
    size = block_size(len(keys))
    order = keys * (size // len(keys))
    random.Random(f"{seed}:{stratum}:{block}").shuffle(order)
    return order


def arm_at(seed: int, stratum: str, position: int, keys: list[str]) -> str:
    """The arm of the ``position``-th (0-based) student randomised in ``stratum``."""
    size = block_size(len(keys))
    return block_order(seed, stratum, position // size, keys)[position % size]


def assign(enrollment: Enrollment, score: float) -> Arm:
    """Stratify ``enrollment`` by its pre-test ``score`` and randomise it to an arm.

    The study row is locked while the stratum's position is counted, so two
    students finishing their pre-test at the same moment get consecutive
    positions.  Withdrawn students keep their position (their arm and
    stratum stay on the withdrawal record), so the sequence never shifts.
    """
    with transaction.atomic():
        study = Study.objects.select_for_update().get(pk=enrollment.study_id)
        arms = {arm.key: arm for arm in study.arms.all()}
        stratum = stratum_for(score)
        position = Enrollment.objects.filter(
            study=study, stratum=stratum, assignment_index__isnull=False
        ).count()
        arm = arms[arm_at(study.seed, stratum, position, list(arms))]
        now = timezone.now()
        enrollment.stratum = stratum
        enrollment.assignment_index = position
        enrollment.arm = arm
        enrollment.assigned_at = now
        enrollment.post_due_at = now + timedelta(days=study.duration_days)
        enrollment.save(update_fields=["stratum", "assignment_index", "arm", "assigned_at", "post_due_at"])
    return arm
