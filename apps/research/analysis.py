"""Statistics of the classmate study (standard library only).

* learning gain = post - pre (percent correct) and Hake's normalised gain
  g = (post - pre) / (100 - pre), per student and for the class means;
* Welch's t-test on the gains (unequal variances; two-sided p from the t
  distribution via the regularised incomplete beta function);
* the Mann-Whitney U test on the gains (exact when there are no ties and both
  groups have at most 20 students, otherwise the normal approximation with
  tie and continuity corrections);
* Cohen's d (pooled SD) and Hedges' g (small-sample corrected) with 95%
  percentile bootstrap confidence intervals (seeded, so reproducible).

scipy is not a dependency of StudyMate; tests check these functions against
textbook values.
"""

from __future__ import annotations

import math
import random
from functools import lru_cache
from statistics import fmean, stdev

ARMS = ("repair", "control")
EVENT_KINDS = ("repair_started", "repair_finished", "review", "quiz", "teachback", "viva")


# ---------------------------------------------------------------------------
# Distributions
# ---------------------------------------------------------------------------
def _betacf(a: float, b: float, x: float) -> float:
    """Continued fraction of the incomplete beta function (modified Lentz)."""
    tiny, eps = 1e-300, 3e-15
    qab, qap, qam = a + b, a + 1.0, a - 1.0
    c, d = 1.0, 1.0 - qab * x / qap
    d = 1.0 / (d if abs(d) > tiny else tiny)
    h = d
    for m in range(1, 400):
        m2 = 2 * m
        aa = m * (b - m) * x / ((qam + m2) * (a + m2))
        d = 1.0 + aa * d
        d = 1.0 / (d if abs(d) > tiny else tiny)
        c = 1.0 + aa / c
        c = c if abs(c) > tiny else tiny
        h *= d * c
        aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))
        d = 1.0 + aa * d
        d = 1.0 / (d if abs(d) > tiny else tiny)
        c = 1.0 + aa / c
        c = c if abs(c) > tiny else tiny
        delta = d * c
        h *= delta
        if abs(delta - 1.0) < eps:
            break
    return h


def betainc(a: float, b: float, x: float) -> float:
    """The regularised incomplete beta function I_x(a, b)."""
    if x <= 0.0:
        return 0.0
    if x >= 1.0:
        return 1.0
    log_front = math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b) + a * math.log(x) + b * math.log1p(-x)
    if x < (a + 1.0) / (a + b + 2.0):
        return math.exp(log_front) * _betacf(a, b, x) / a
    return 1.0 - math.exp(log_front) * _betacf(b, a, 1.0 - x) / b


def t_two_sided_p(t: float, df: float) -> float:
    """P(|T| >= |t|) for Student's t with ``df`` degrees of freedom."""
    if math.isinf(t):
        return 0.0
    return min(1.0, betainc(df / 2.0, 0.5, df / (df + t * t)))


def normal_two_sided_p(z: float) -> float:
    return math.erfc(abs(z) / math.sqrt(2.0))


# ---------------------------------------------------------------------------
# Tests and effect sizes
# ---------------------------------------------------------------------------
def welch(a: list[float], b: list[float]) -> dict | None:
    """Welch's unequal-variances t-test of mean(a) - mean(b)."""
    if len(a) < 2 or len(b) < 2:
        return None
    va, vb = stdev(a) ** 2 / len(a), stdev(b) ** 2 / len(b)
    if va + vb == 0:
        return None
    t = (fmean(a) - fmean(b)) / math.sqrt(va + vb)
    df = (va + vb) ** 2 / (va ** 2 / (len(a) - 1) + vb ** 2 / (len(b) - 1))
    return {"t": t, "df": df, "p": t_two_sided_p(t, df)}


def _ranks(values: list[float]) -> tuple[list[float], list[int]]:
    """Average ranks (1-based) and the sizes of the tied groups."""
    order = sorted(range(len(values)), key=values.__getitem__)
    ranks = [0.0] * len(values)
    ties, i = [], 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and values[order[j + 1]] == values[order[i]]:
            j += 1
        for k in range(i, j + 1):
            ranks[order[k]] = (i + j) / 2.0 + 1.0
        if j > i:
            ties.append(j - i + 1)
        i = j + 1
    return ranks, ties


@lru_cache(maxsize=None)
def _u_counts(m: int, n: int) -> tuple[int, ...]:
    """Number of orderings of m and n distinct values giving U = 0..m*n."""
    if m == 0 or n == 0:
        return (1,)
    with_last_from_a = _u_counts(m - 1, n)  # the largest value is from a: it beats all n of b
    with_last_from_b = _u_counts(m, n - 1)
    counts = [0] * (m * n + 1)
    for u, c in enumerate(with_last_from_a):
        counts[u + n] += c
    for u, c in enumerate(with_last_from_b):
        counts[u] += c
    return tuple(counts)


EXACT_MAX = 20


def mann_whitney(a: list[float], b: list[float]) -> dict | None:
    """Two-sided Mann-Whitney U test; ``u`` counts the pairs where a beats b."""
    m, n = len(a), len(b)
    if m == 0 or n == 0:
        return None
    ranks, ties = _ranks(list(a) + list(b))
    u = sum(ranks[:m]) - m * (m + 1) / 2.0
    mu = m * n / 2.0
    if not ties and m <= EXACT_MAX and n <= EXACT_MAX:
        counts = _u_counts(m, n)
        tail = sum(counts[: int(min(u, m * n - u)) + 1]) / math.comb(m + n, m)
        return {"u": u, "z": None, "p": min(1.0, 2.0 * tail), "method": "exact"}
    total = m + n
    tie_term = sum(t ** 3 - t for t in ties) / (total * (total - 1))
    sigma = math.sqrt(m * n / 12.0 * ((total + 1) - tie_term))
    if sigma == 0:
        return {"u": u, "z": 0.0, "p": 1.0, "method": "normal"}
    z = (u - mu - math.copysign(0.5, u - mu)) / sigma if u != mu else 0.0
    return {"u": u, "z": z, "p": normal_two_sided_p(z), "method": "normal"}


def cohen_d(a: list[float], b: list[float]) -> float | None:
    if len(a) < 2 or len(b) < 2:
        return None
    pooled = ((len(a) - 1) * stdev(a) ** 2 + (len(b) - 1) * stdev(b) ** 2) / (len(a) + len(b) - 2)
    if pooled <= 0:
        return None
    return (fmean(a) - fmean(b)) / math.sqrt(pooled)


def hedges_g(a: list[float], b: list[float]) -> float | None:
    d = cohen_d(a, b)
    if d is None:
        return None
    return d * (1.0 - 3.0 / (4.0 * (len(a) + len(b)) - 9.0))


def bootstrap_ci(a: list[float], b: list[float], statistic, *, resamples: int = 2000, seed: int = 0,
                 level: float = 0.95) -> tuple[float, float] | None:
    """Percentile bootstrap interval of ``statistic(a, b)``, resampling each group."""
    if len(a) < 2 or len(b) < 2:
        return None
    rng = random.Random(seed)
    values = []
    for _ in range(resamples):
        value = statistic(rng.choices(a, k=len(a)), rng.choices(b, k=len(b)))
        if value is not None:
            values.append(value)
    if len(values) < resamples // 2:
        return None
    values.sort()
    alpha = (1.0 - level) / 2.0
    low = values[int(math.floor(alpha * (len(values) - 1)))]
    high = values[int(math.ceil((1.0 - alpha) * (len(values) - 1)))]
    return low, high


def hake(pre: float, post: float, top: float = 100.0) -> float | None:
    """Hake's normalised gain: the share of the possible improvement achieved."""
    if pre >= top:
        return None
    return (post - pre) / (top - pre)


# ---------------------------------------------------------------------------
# A whole study
# ---------------------------------------------------------------------------
def _describe(values: list[float]) -> dict:
    return {
        "mean": fmean(values) if values else None,
        "sd": stdev(values) if len(values) > 1 else None,
    }


def summarise(rows: list[dict], *, resamples: int = 2000, seed: int = 0) -> dict:
    """Per-arm description and the repair-vs-control comparison of the gains.

    ``rows``: one dict per enrolment with ``arm`` (None before randomisation),
    ``stratum``, ``pre``, ``post`` (None when missing), ``withdrawn`` (bool)
    ``events`` (kind -> count) and ``status`` (``services.state``; students
    of a live study without a post-test are "in progress", not lost).  Gains
    are analysed for the students with both tests (complete cases); attrition
    (withdrawn + no post-test once the study ended) is reported per arm.
    """
    arms: dict = {}
    for key in ARMS:
        members = [r for r in rows if r["arm"] == key]
        active = [r for r in members if not r["withdrawn"]]
        complete = [r for r in active if r["pre"] is not None and r["post"] is not None]
        # Still studying (the study is live): not lost yet.  Rows without a status count as ended.
        waiting = [r for r in active if (r["pre"] is None or r["post"] is None) and r.get("status", "closed") != "closed"]
        pre = [r["pre"] for r in complete]
        post = [r["post"] for r in complete]
        gains = [r["post"] - r["pre"] for r in complete]
        norm = [g for g in (hake(r["pre"], r["post"]) for r in complete) if g is not None]
        pre_mean, post_mean = (fmean(pre), fmean(post)) if complete else (None, None)
        arms[key] = {
            "randomised": len(members),
            "withdrawn": len(members) - len(active),
            "in_progress": len(waiting),
            "missing_post": len(active) - len(complete) - len(waiting),
            "completed": len(complete),
            "attrition": (len(members) - len(complete) - len(waiting)) / len(members) if members else None,
            "pre": _describe(pre),
            "post": _describe(post),
            "gain": _describe(gains),
            "normalised_gain": _describe(norm),
            "class_normalised_gain": hake(pre_mean, post_mean) if complete else None,
            "exposure": {
                kind: (fmean([r["events"].get(kind, 0) for r in active]) if active else None)
                for kind in EVENT_KINDS
            },
            "gains": gains,
        }
    strata = {
        stratum: {key: sum(1 for r in rows if r["arm"] == key and r["stratum"] == stratum) for key in ARMS}
        for stratum in ("low", "mid", "high")
    }
    repair, control = arms["repair"].pop("gains"), arms["control"].pop("gains")
    comparison = None
    if len(repair) >= 2 and len(control) >= 2:
        comparison = {
            "gain_difference": fmean(repair) - fmean(control),
            "welch": welch(repair, control),
            "mann_whitney": mann_whitney(repair, control),
            "cohen_d": cohen_d(repair, control),
            "hedges_g": hedges_g(repair, control),
            "cohen_d_ci": bootstrap_ci(repair, control, cohen_d, resamples=resamples, seed=seed),
            "hedges_g_ci": bootstrap_ci(repair, control, hedges_g, resamples=resamples, seed=seed),
        }
    return {
        "consented": len(rows),
        "awaiting_pretest": sum(1 for r in rows if r["arm"] is None and not r["withdrawn"]),
        "withdrawn_before_randomisation": sum(1 for r in rows if r["arm"] is None and r["withdrawn"]),
        "arms": arms,
        "strata": strata,
        "comparison": comparison,
    }
