"""Bayesian Knowledge Tracing with prerequisite propagation (pure Python, no database).

The same code runs online (``apps.learner.services``), when history is
replayed (backfill, refit) and in the offline evaluation
(``evaluate_learner_model``), so the numbers in the report describe exactly
what the app does.

* ``update`` is the standard BKT step (Corbett & Anderson, 1995) extended to
  a fractional observation ``score`` in 0..1 (partial credit: the posterior is
  the score-weighted mix of the right/wrong posteriors) and an observation
  ``weight`` (how strongly an item is about the concept; a hint request is
  weak evidence).
* ``Tracer`` keeps the probabilities of a set of concepts and, after every
  direct observation, propagates a softer observation to the concept's
  prerequisites (up to two hops, scaled by edge weight): failing a concept
  lowers the inferred readiness of what it builds on, succeeding raises it a
  little.
* ``rank_root_causes`` ranks concepts by (1 - mastery) x missed answers on the
  concept and on its dependents x path weight.
* ``next_best_step`` picks the concept with the highest expected gain.
"""

from __future__ import annotations

import itertools
import math
from collections import defaultdict
from collections.abc import Callable, Iterable, Mapping, Sequence
from typing import Any
from dataclasses import dataclass, field

EPSILON = 1e-4

#: Strength of the observation passed to a prerequisite, per unit of edge weight.
PROPAGATE_FAIL = 0.5
PROPAGATE_PASS = 0.2
#: Propagation stops below this weight or after this many hops.
PROPAGATE_MIN_WEIGHT = 0.05
#: Most inferred evidence a prerequisite takes from one batch (one quiz), before the discount.
PROPAGATE_CAP = 0.6
PROPAGATE_DEPTH = 2

#: Mastery at which a concept counts as learnt.
MASTERED = 0.7
#: How much a concept's own misses count towards blaming it (vs. its dependents' misses).
SELF_BLAME = 0.5
ROOT_CAUSE_DEPTH = 3


@dataclass(frozen=True)
class Params:
    p_init: float = 0.2
    p_learn: float = 0.15
    p_guess: float = 0.2
    p_slip: float = 0.1

    def as_dict(self) -> dict:
        return {"p_init": self.p_init, "p_learn": self.p_learn, "p_guess": self.p_guess, "p_slip": self.p_slip}


def clamp(p: float) -> float:
    return min(1.0 - EPSILON, max(EPSILON, p))


def p_correct(p: float, params: Params) -> float:
    """Probability of a correct answer when the concept is known with probability ``p``."""
    return clamp(p * (1.0 - params.p_slip) + (1.0 - p) * params.p_guess)


def posterior(p: float, score: float, params: Params) -> float:
    """P(known | observation) for a fractional observation ``score`` in 0..1."""
    correct = p_correct(p, params)
    if_right = p * (1.0 - params.p_slip) / correct
    if_wrong = p * params.p_slip / (1.0 - correct)
    return score * if_right + (1.0 - score) * if_wrong


def update(p: float, score: float, params: Params, *, weight: float = 1.0, learn: bool = True) -> float:
    """One BKT step: condition on the observation, then the chance to learn from practice."""
    score = min(1.0, max(0.0, float(score)))
    weight = min(1.0, max(0.0, float(weight)))
    p = clamp(p)
    after = p + weight * (posterior(p, score, params) - p)
    if learn:
        after += (1.0 - after) * params.p_learn * weight
    return clamp(after)


def log_likelihood(p: float, score: float, params: Params) -> float:
    correct = p_correct(p, params)
    return score * math.log(correct) + (1.0 - score) * math.log(1.0 - correct)


@dataclass
class Observation:
    concept: Any
    before: float
    after: float
    #: Prerequisites whose inferred mastery moved: ``{concept: (before, after, weight)}``.
    inferred: dict = field(default_factory=dict)


@dataclass(frozen=True)
class Item:
    """One observation: ``direct`` ones (an answer, a card review) also mean practice and are propagated."""

    concept: Any
    score: float
    weight: float = 1.0
    direct: bool = True


class Tracer:
    """Mastery probabilities of a student over the concepts of one course.

    Observations arrive in batches (one quiz attempt, one card review).  Each
    direct observation updates its concept by BKT.  Then every prerequisite
    (up to two hops) of the batch's concepts that was not itself observed in
    the batch gets one soft observation: the path-weighted mean score of the
    answers that point to it, with weight = min(cap, summed path weight),
    discounted by the evidence the prerequisite already has
    (``1 / (1 + direct observations + inferred weight so far)``): inferred
    evidence never outweighs what the student showed on the concept itself,
    and repeated indirect hints about the same concept have diminishing
    returns (they are correlated, not independent).  The inferred change is
    reported on the batch's first observation that pointed to it.
    """

    def __init__(
        self,
        params: Params,
        prerequisites: Mapping[Any, Sequence[tuple[Any, float]]] | None = None,
        *,
        propagate: bool = True,
        state: Mapping[Any, float] | None = None,
        counts: Mapping[Any, int] | None = None,
        inferred: Mapping[Any, float] | None = None,
    ):
        self.params = params
        self.prerequisites = prerequisites or {}
        self.propagate = propagate
        self.p: dict = dict(state or {})
        self.n: dict = defaultdict(int, counts or {})
        self.inferred: dict = defaultdict(float, inferred or {})

    def probability(self, concept) -> float:
        return self.p.get(concept, self.params.p_init)

    def predict(self, concept) -> float:
        return p_correct(self.probability(concept), self.params)

    def observe(self, concept, score: float, *, weight: float = 1.0, direct: bool = True) -> Observation:
        return self.observe_batch([Item(concept, score, weight, direct)])[0]

    def observe_batch(self, items: Sequence[Item]) -> list[Observation]:
        results = []
        observed = set()
        for item in items:
            before = self.probability(item.concept)
            after = update(before, item.score, self.params, weight=item.weight, learn=item.direct)
            self.p[item.concept] = after
            if item.direct:
                self.n[item.concept] += 1
                observed.add(item.concept)
            results.append(Observation(item.concept, before, after))
        if not self.propagate:
            return results
        # Collect the evidence each prerequisite receives from this batch ...
        received: dict = {}
        for index, item in enumerate(items):
            if not item.direct:
                continue
            strength = item.weight * (PROPAGATE_FAIL * (1.0 - item.score) + PROPAGATE_PASS * item.score)
            for prerequisite, path in ancestors(self.prerequisites, item.concept, strength, PROPAGATE_DEPTH):
                if prerequisite in observed:
                    continue
                entry = received.setdefault(prerequisite, [0.0, 0.0, index])
                entry[0] += path
                entry[1] += path * item.score
        # ... and apply it as one soft observation per prerequisite (so ten misses in one quiz
        # count as strong evidence, not as ten independent ones).
        for prerequisite, (total, scored, index) in sorted(received.items(), key=lambda kv: str(kv[0])):
            weight = min(PROPAGATE_CAP, total) / (1 + self.n[prerequisite] + self.inferred[prerequisite])
            if weight < PROPAGATE_MIN_WEIGHT:
                continue
            old = self.probability(prerequisite)
            new = update(old, scored / total, self.params, weight=weight, learn=False)
            self.p[prerequisite] = new
            self.inferred[prerequisite] += weight
            results[index].inferred[prerequisite] = (old, new, weight)
        return results


def ancestors(prerequisites, concept, start: float, depth: int, minimum: float = 0.0) -> list[tuple[Any, float]]:
    best: dict = {}
    frontier = [(concept, start)]
    for _ in range(depth):
        following = []
        for node, weight in frontier:
            for prerequisite, edge_weight in prerequisites.get(node, ()):
                path = weight * edge_weight
                if prerequisite != concept and path >= minimum and path > best.get(prerequisite, 0.0):
                    best[prerequisite] = path
                    following.append((prerequisite, path))
        frontier = following
    return sorted(best.items(), key=lambda item: (-item[1], str(item[0])))


# ---------------------------------------------------------------------------
# Fitting
# ---------------------------------------------------------------------------
GRID = {
    "p_init": (0.1, 0.2, 0.3, 0.45, 0.6),
    "p_learn": (0.05, 0.1, 0.15, 0.25, 0.35),
    "p_guess": (0.1, 0.15, 0.2, 0.25, 0.3),
    "p_slip": (0.05, 0.1, 0.15, 0.2),
}


def sequence_log_likelihood(sequences: Iterable[Sequence[tuple[float, float]]], params: Params) -> float:
    total = 0.0
    for sequence in sequences:
        p = params.p_init
        for score, weight in sequence:
            total += weight * log_likelihood(p, score, params)
            p = update(p, score, params, weight=weight)
    return total


def fit_params(sequences: Sequence[Sequence[tuple[float, float]]], grid: Mapping[str, Sequence[float]] = GRID,
               ) -> tuple[Params, float]:
    """Grid search for the parameters that maximise the likelihood of the observation sequences.

    ``sequences`` holds one list of ``(score, weight)`` per (student, concept).
    Combinations with guess + slip >= 0.5 are skipped (the model would be
    unidentifiable: a "known" student would answer worse than chance).
    """
    best, best_ll = None, -math.inf
    for p_init, p_learn, p_guess, p_slip in itertools.product(
            grid["p_init"], grid["p_learn"], grid["p_guess"], grid["p_slip"]):
        if p_guess + p_slip >= 0.5:
            continue
        params = Params(p_init, p_learn, p_guess, p_slip)
        ll = sequence_log_likelihood(sequences, params)
        if ll > best_ll:
            best, best_ll = params, ll
    return best or Params(), best_ll


# ---------------------------------------------------------------------------
# Diagnosis
# ---------------------------------------------------------------------------
@dataclass
class RootCause:
    concept: Any
    score: float = 0.0
    own_missed: float = 0.0
    #: Dependents whose misses point here: ``{concept: missed}``.
    dependents: dict = field(default_factory=dict)

    @property
    def kind(self) -> str:
        return "prerequisite" if self.dependents and sum(self.dependents.values()) >= self.own_missed else "self"


def rank_root_causes(
    probability: Callable[[Any], float],
    prerequisites: Mapping[Any, Sequence[tuple[Any, float]]],
    missed: Mapping[Any, float],
    *,
    mastered: float = MASTERED,
) -> list[RootCause]:
    """Concepts most likely to explain the missed answers, best first.

    Each missed answer on concept D blames D itself (``SELF_BLAME``) and every
    prerequisite P of D within ``ROOT_CAUSE_DEPTH`` hops (path weight); the
    blame is scaled by (1 - mastery). Concepts already mastered are skipped.
    """
    causes: dict = {}
    for concept, count in missed.items():
        if count <= 0 or probability(concept) >= mastered:
            continue
        cause = causes.setdefault(concept, RootCause(concept))
        cause.score += (1.0 - probability(concept)) * count * SELF_BLAME
        cause.own_missed += count
        for prerequisite, path in ancestors(prerequisites, concept, 1.0, ROOT_CAUSE_DEPTH):
            p = probability(prerequisite)
            if p >= mastered:
                continue
            blamed = causes.setdefault(prerequisite, RootCause(prerequisite))
            blamed.score += (1.0 - p) * count * path
            blamed.dependents[concept] = blamed.dependents.get(concept, 0.0) + count
    return sorted(causes.values(), key=lambda c: (-c.score, str(c.concept)))


@dataclass
class Step:
    concept: Any
    gain: float
    reason: str  # root_cause | unlocks | practice | due_cards | start


def next_best_step(
    concepts: Sequence[Any],
    probability: Callable[[Any], float],
    prerequisites: Mapping[Any, Sequence[tuple[Any, float]]],
    *,
    root_causes: Sequence[RootCause] = (),
    due: Mapping[Any, int] | None = None,
    observed: Iterable[Any] = (),
    mastered: float = MASTERED,
) -> Step | None:
    """The concept to study next: a root cause if there is one, else the highest expected gain.

    gain = (1 - mastery) x (1 + 0.5 x weighted dependents) x readiness + 0.05 x due cards,
    where readiness halves when a prerequisite is not yet at 50%.
    """
    if root_causes:
        top = root_causes[0]
        return Step(top.concept, round(top.score, 4), "root_cause")
    due = due or {}
    observed = set(observed)
    dependents: dict = defaultdict(float)
    for concept, items in prerequisites.items():
        for prerequisite, weight in items:
            dependents[prerequisite] += weight
    best: Step | None = None
    for concept in concepts:
        p = probability(concept)
        cards = min(5, int(due.get(concept, 0)))
        if p >= mastered and not cards:
            continue
        ready = all(probability(pre) >= 0.5 for pre, _ in prerequisites.get(concept, ()))
        gain = (1.0 - p) * (1.0 + 0.5 * dependents[concept]) * (1.0 if ready else 0.5) + 0.05 * cards
        if p >= mastered:
            reason = "due_cards"
        elif concept not in observed:
            reason = "start"
        else:
            reason = "unlocks" if dependents[concept] else "practice"
        if best is None or gain > best.gain:
            best = Step(concept, round(gain, 4), reason)
    return best
