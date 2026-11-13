"""Offline evaluation of the learner model (RQ1).

"Does a prerequisite-aware learner model predict the next answer better than
per-item spaced repetition?"  Every predictor sees a student's answers in the
order they were given, one quiz (batch) at a time, and predicts each answer of
the next quiz *before* it is submitted, exactly as the app updates mastery on
submission.  Predictors:

* ``bkt_prop``: BKT with prerequisite propagation (what the app runs),
* ``bkt``: the same BKT without propagation,
* ``bkt_prop_fit`` / ``bkt_fit``: both with parameters fitted (grid search,
  ``apps.learner.bkt.fit_params``) on a disjoint set of training students,
* ``sm2``: the SM-2 recall probability of the item (``0.9 ** (days since the
  last review / interval)``; items not yet learnt: the running accuracy),
* ``concept_avg``: the student's running accuracy on the concept (smoothed
  towards the global rate by one pseudo-answer),
* ``global_avg``: the running accuracy of all answers seen so far.

Data: a student simulator with a known prerequisite graph and known weak
prerequisite per student, and the replayed answer log of the database.
Everything is seeded, so a rerun gives the same numbers.
"""

from __future__ import annotations

import math
import random
from collections import Counter, defaultdict
from dataclasses import dataclass, field

from apps.quizzes.scheduling import SM2State, sm2

from . import bkt

PREDICTORS = ("bkt_prop", "bkt", "bkt_prop_fit", "bkt_fit", "sm2", "concept_avg", "global_avg")
LABELS = {
    "bkt_prop": "BKT + prerequisite propagation (app)",
    "bkt": "BKT without propagation",
    "bkt_prop_fit": "BKT + propagation, fitted parameters",
    "bkt_fit": "BKT, fitted parameters",
    "sm2": "SM-2 recall probability (per item)",
    "concept_avg": "Per-concept running average (smoothed)",
    "global_avg": "Global running average",
}


# ---------------------------------------------------------------------------
# Metrics
# ---------------------------------------------------------------------------
def auc(labels: list[int], scores: list[float]) -> float:
    """Area under the ROC curve (Mann-Whitney U with average ranks for ties)."""
    positives = sum(labels)
    negatives = len(labels) - positives
    if not positives or not negatives:
        return float("nan")
    order = sorted(range(len(scores)), key=lambda i: scores[i])
    ranks = [0.0] * len(scores)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and scores[order[j + 1]] == scores[order[i]]:
            j += 1
        for k in range(i, j + 1):
            ranks[order[k]] = (i + j) / 2 + 1
        i = j + 1
    rank_sum = sum(r for r, y in zip(ranks, labels) if y)
    return (rank_sum - positives * (positives + 1) / 2) / (positives * negatives)


def log_loss(labels: list[int], scores: list[float]) -> float:
    total = 0.0
    for y, p in zip(labels, scores):
        p = min(1 - 1e-6, max(1e-6, p))
        total -= y * math.log(p) + (1 - y) * math.log(1 - p)
    return total / max(1, len(labels))


def accuracy(labels: list[int], scores: list[float]) -> float:
    return sum((p >= 0.5) == bool(y) for y, p in zip(labels, scores)) / max(1, len(labels))


def summarise(labels, scores) -> dict:
    return {"auc": auc(labels, scores), "accuracy": accuracy(labels, scores), "log_loss": log_loss(labels, scores),
            "n": len(labels)}


# ---------------------------------------------------------------------------
# Answer logs (shared by the simulator and the database replay)
# ---------------------------------------------------------------------------
@dataclass
class Answer:
    item: object                 # question / flashcard identity (SM-2 is per item)
    concepts: list               # [(concept, link weight)]
    score: float                 # 0..1
    day: float                   # days since the student's first answer


@dataclass
class StudentLog:
    student: object
    graph: dict                  # concept -> [(prerequisite, weight)] as the model sees it
    batches: list = field(default_factory=list)   # [[Answer]] one per quiz / review


class Predictors:
    """All predictors for one student; ``predict`` before a batch, ``update`` after it."""

    def __init__(self, log: StudentLog, default: bkt.Params, fitted: bkt.Params, population: list):
        self.tracers = {
            "bkt_prop": bkt.Tracer(default, log.graph, propagate=True),
            "bkt": bkt.Tracer(default, log.graph, propagate=False),
            "bkt_prop_fit": bkt.Tracer(fitted, log.graph, propagate=True),
            "bkt_fit": bkt.Tracer(fitted, log.graph, propagate=False),
        }
        self.sm2: dict = {}       # item -> (state, last day)
        self.concept: dict = defaultdict(lambda: [0.0, 0])
        self.population = population  # [sum, count] shared by every student (global running average)

    def _global(self) -> float:
        total, count = self.population
        return total / count if count else 0.5

    def predict(self, answer: Answer) -> dict:
        out = {}
        weight = sum(w for _, w in answer.concepts) or 1.0
        for name, tracer in self.tracers.items():
            out[name] = sum(tracer.predict(c) * w for c, w in answer.concepts) / weight
        state = self.sm2.get(answer.item)
        if state is None or state[0].repetitions == 0:
            out["sm2"] = self._global()
        else:
            elapsed = max(0.0, answer.day - state[1])
            out["sm2"] = 0.9 ** (elapsed / max(1, state[0].interval_days))
        # Running accuracy on the concept, smoothed towards the global rate by one pseudo-answer.
        prior = self._global()
        weight_sum = sum(w for _, w in answer.concepts) or 1.0
        out["concept_avg"] = sum((self.concept[c][0] + prior) / (self.concept[c][1] + 1) * w
                                 for c, w in answer.concepts) / weight_sum
        out["global_avg"] = self._global()
        return out

    def update(self, batch: list) -> None:
        items = [bkt.Item(c, a.score, w, True) for a in batch for c, w in a.concepts]
        for tracer in self.tracers.values():
            tracer.observe_batch(items)
        for a in batch:
            state = self.sm2.get(a.item, (SM2State(), a.day))[0]
            self.sm2[a.item] = (sm2(state, 4 if a.score >= 0.5 else 1), a.day)
            for c, _ in a.concepts:
                self.concept[c][0] += a.score
                self.concept[c][1] += 1
            self.population[0] += a.score
            self.population[1] += 1


def evaluate_logs(logs: list[StudentLog], default: bkt.Params, fitted: bkt.Params) -> dict:
    """Metrics per predictor on every answer (``all``) and on first answers about a concept (``first``)."""
    labels: dict = {"all": [], "first": []}
    scores: dict = {part: {name: [] for name in PREDICTORS} for part in labels}
    population = [0.0, 0]
    for log in logs:
        predictors = Predictors(log, default, fitted, population)
        seen: set = set()
        for batch in log.batches:
            predictions = [predictors.predict(a) for a in batch]
            for answer, prediction in zip(batch, predictions):
                parts = ["all"] + (["first"] if not any(c in seen for c, _ in answer.concepts) else [])
                for part in parts:
                    labels[part].append(1 if answer.score >= 0.5 else 0)
                    for name in PREDICTORS:
                        scores[part][name].append(prediction[name])
            predictors.update(batch)
            seen.update(c for a in batch for c, _ in a.concepts)
    return {part: {name: summarise(labels[part], scores[part][name]) for name in PREDICTORS} for part in labels}


def fit_on(logs: list[StudentLog]) -> bkt.Params:
    sequences: dict = defaultdict(list)
    for log in logs:
        for batch in log.batches:
            for answer in batch:
                for concept, weight in answer.concepts:
                    sequences[(log.student, concept)].append((answer.score, weight))
    params, _ = bkt.fit_params(list(sequences.values()))
    return params


# ---------------------------------------------------------------------------
# Student simulator
# ---------------------------------------------------------------------------
@dataclass
class SimConfig:
    students: int = 400
    courses: int = 20
    concepts: int = 12
    sessions: int = 6
    questions: int = 8
    items_per_concept: int = 3
    p_known: float = 0.85        # chance a concept outside the weak subtree is known at the start
    guess: float = 0.25          # four-option multiple choice
    slip: float = 0.12
    learn: float = 0.08          # per practice, only once every prerequisite is known
    edge_drop: float = 0.2       # noisy map: share of true edges the extractor misses
    edge_add: float = 0.15       # noisy map: spurious edges, as a share of the true edges
    seed: int = 2026


def make_graph(rng: random.Random, n: int) -> dict:
    """A random prerequisite DAG over concepts 0..n-1 (edges only from earlier concepts)."""
    graph: dict = {}
    for i in range(1, n):
        parents = rng.sample(range(max(0, i - 4), i), min(i, 1 if rng.random() < 0.6 else 2))
        graph[i] = [(p, round(rng.uniform(0.5, 1.0), 2)) for p in sorted(parents)]
    return graph


def descendants(graph: dict, root) -> set:
    children = defaultdict(list)
    for node, parents in graph.items():
        for parent, _ in parents:
            children[parent].append(node)
    seen, todo = set(), [root]
    while todo:
        for child in children[todo.pop()]:
            if child not in seen:
                seen.add(child)
                todo.append(child)
    return seen


def noisy_graph(rng: random.Random, graph: dict, n: int, drop: float, add: float) -> dict:
    """What an imperfect extractor might produce: some true edges missing, some spurious ones added."""
    edges = {(p, c): w for c, parents in graph.items() for p, w in parents if rng.random() >= drop}
    true_pairs = {(p, c) for c, parents in graph.items() for p, _ in parents}
    wanted = round(add * len(true_pairs))
    attempts = 0
    while wanted > 0 and attempts < 1000:
        attempts += 1
        a, b = sorted(rng.sample(range(n), 2))
        if (a, b) not in true_pairs and (a, b) not in edges:
            edges[(a, b)] = round(rng.uniform(0.3, 0.7), 2)
            wanted -= 1
    out: dict = defaultdict(list)
    for (p, c), w in sorted(edges.items()):
        out[c].append((p, w))
    return dict(out)


@dataclass
class SimStudent:
    log_true: StudentLog
    log_noisy: StudentLog
    root: int
    root_known_after: list = field(default_factory=list)   # was the root learnt by the end of session k?
    concepts: int = 0


def simulate(config: SimConfig) -> list[SimStudent]:
    rng = random.Random(config.seed)
    courses = []
    for _ in range(config.courses):
        graph = make_graph(rng, config.concepts)
        courses.append((graph, noisy_graph(rng, graph, config.concepts, config.edge_drop, config.edge_add)))
    students = []
    for index in range(config.students):
        graph, noisy = courses[index % config.courses]
        candidates = sorted({p for parents in graph.values() for p, _ in parents})
        root = rng.choice(candidates)
        weak = descendants(graph, root) | {root}
        known = {c: (c not in weak and rng.random() < config.p_known) for c in range(config.concepts)}
        batches, root_known = [], []
        for session in range(config.sessions):
            batch = []
            for _ in range(config.questions):
                concept = rng.randrange(config.concepts)
                item = (index % config.courses, concept, rng.randrange(config.items_per_concept))
                correct = rng.random() < ((1 - config.slip) if known[concept] else config.guess)
                batch.append(Answer(item=item, concepts=[(concept, 1.0)], score=1.0 if correct else 0.0,
                                    day=session * 2.0))
                ready = all(known[p] for p, _ in graph.get(concept, ()))
                if not known[concept] and ready and rng.random() < config.learn:
                    known[concept] = True
            batches.append(batch)
            root_known.append(known[root])
        students.append(SimStudent(
            log_true=StudentLog(index, graph, batches), log_noisy=StudentLog(index, noisy, batches), root=root,
            root_known_after=root_known, concepts=config.concepts,
        ))
    return students


# ---------------------------------------------------------------------------
# Root-cause diagnosis on simulated students
# ---------------------------------------------------------------------------
DIAGNOSERS = ("ours", "ours_no_graph", "lowest_mastery", "most_missed")
DIAGNOSER_LABELS = {
    "ours": "Root-cause ranking (BKT + propagation + map)",
    "ours_no_graph": "Same ranking without the map (self-blame only)",
    "lowest_mastery": "Lowest BKT mastery among missed concepts",
    "most_missed": "Most-missed concept",
}


def diagnose_student(log: StudentLog, sessions: int, params: bkt.Params) -> dict:
    """Ranked candidate root causes after ``sessions`` quizzes, per diagnoser."""
    tracer = bkt.Tracer(params, log.graph, propagate=True)
    plain = bkt.Tracer(params, log.graph, propagate=False)
    missed: Counter = Counter()
    for batch in log.batches[:sessions]:
        items = [bkt.Item(c, a.score, w, True) for a in batch for c, w in a.concepts]
        tracer.observe_batch(items)
        plain.observe_batch(items)
        for a in batch:
            if a.score < 0.5:
                for c, w in a.concepts:
                    missed[c] += w
    ours = [c.concept for c in bkt.rank_root_causes(tracer.probability, log.graph, missed)]
    no_graph = [c.concept for c in bkt.rank_root_causes(tracer.probability, {}, missed)]
    lowest = sorted(missed, key=lambda c: (plain.probability(c), -missed[c], c))
    most = sorted(missed, key=lambda c: (-missed[c], plain.probability(c), c))
    return {"ours": ours, "ours_no_graph": no_graph, "lowest_mastery": lowest, "most_missed": most}


def root_cause_accuracy(students: list[SimStudent], *, sessions: int, noisy: bool, params: bkt.Params) -> dict:
    hits = {name: [0, 0] for name in DIAGNOSERS}   # top-1, top-3
    evaluated = 0
    for student in students:
        if student.root_known_after[sessions - 1]:
            continue  # the weak prerequisite was learnt meanwhile: no single true answer
        evaluated += 1
        ranked = diagnose_student(student.log_noisy if noisy else student.log_true, sessions, params)
        for name, order in ranked.items():
            hits[name][0] += int(order[:1] == [student.root])
            hits[name][1] += int(student.root in order[:3])
    return {
        "students": evaluated,
        **{name: {"top1": h[0] / max(1, evaluated), "top3": h[1] / max(1, evaluated)} for name, h in hits.items()},
    }


# ---------------------------------------------------------------------------
# The database's answer log
# ---------------------------------------------------------------------------
def database_logs() -> list[StudentLog]:
    """Every (student, course) answer log in the database, as the app recorded it (``MasteryEvent``)."""
    from .models import MasteryEvent
    from .services import course_graph

    rows = (MasteryEvent.objects.filter(source__in=(MasteryEvent.Source.QUIZ, MasteryEvent.Source.FLASHCARD))
            .order_by("user_id", "course_id", "occurred_at", "id")
            .values_list("user_id", "course_id", "concept_id", "score", "weight", "attempt_id", "question_id",
                         "flashcard_id", "occurred_at"))
    logs: list[StudentLog] = []
    graphs: dict = {}
    current = None
    first_day = None
    for user_id, course_id, concept_id, score, weight, attempt_id, question_id, flashcard_id, at in rows:
        if current is None or current.student != (user_id, course_id):
            if course_id not in graphs:
                from apps.courses.models import Course

                graphs[course_id] = dict(course_graph(Course.objects.get(pk=course_id)).prerequisites)
            current = StudentLog((user_id, course_id), graphs[course_id])
            logs.append(current)
            first_day = at
        day = (at - first_day).total_seconds() / 86400
        item = ("q", question_id) if question_id else ("f", flashcard_id)
        batch_key = ("a", attempt_id) if attempt_id else ("t", item, at)
        if not current.batches or current.batches[-1][0] != batch_key:
            current.batches.append((batch_key, {}))
        answers = current.batches[-1][1]
        if item not in answers:
            answers[item] = Answer(item=item, concepts=[], score=float(score), day=day)
        answers[item].concepts.append((concept_id, float(weight)))
    for log in logs:
        log.batches = [list(answers.values()) for _, answers in log.batches]
    return logs
