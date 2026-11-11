"""Experimental evaluation of the RAG pipeline.

The proposal (objective g) asks for a comparison of the grounded pipeline with
a plain LLM baseline over a fixed question set, together with the effect of
the chunk size, the number of retrieved passages (top-k) and the refusal
threshold.

The harness reuses the same retrieval, prompting and generation code the
tutor uses, so the numbers describe the system the students talk to rather
than a re-implementation of it.

How an answer is judged
-----------------------
Judging an answer needs a yardstick that does not depend on the model that
produced it, otherwise the comparison measures the judge rather than the
system.  Every in-scope question therefore carries a short list of *key
points* - the terms a correct answer has to use - and an answer is scored by
how many of them it contains.  The rubric is deterministic, needs no API
calls and gives the same numbers every time it is run.

A model-based judge is available as well (``judge="model"``).  It is the
better yardstick where a real model is configured, but it costs an API call
per answer and is not reproducible to the last decimal, so it is reported
*next to* the rubric rather than instead of it.

What the numbers mean
----------------------
* *answer correctness* - the share of in-scope questions that were answered
  and whose answer covers enough key points.
* *retrieval hit rate* - the share of in-scope questions for which the
  retrieved passages actually contained the answer.  This separates a
  retrieval failure from a generation failure.
* *refusal accuracy* - the share of out-of-scope questions the system
  refused.  Answering them is the failure mode this project exists to
  prevent.
* *groundedness* - the share of the answer's words that also occur in the
  material.  It is the numerical form of "the answer came from the
  material".
* *response time* - how long the pipeline took, which is what a student
  waits for.
"""

from __future__ import annotations

import json
import logging
import statistics
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Sequence

from django.conf import settings

from .dev_provider import tokenize
from .rag import RAGService
from .vector_store import RetrievedChunk, VectorStore, build_metadata

logger = logging.getLogger("studymate.ai")

#: Share of the key points an answer has to contain to count as correct.
CORRECT_COVERAGE = 0.6

#: Share of the key points a retrieved passage has to contain for the
#: retrieval to count as a hit.
HIT_COVERAGE = 0.5

#: Owner and course the evaluation material is indexed under.  They are
#: synthetic: the evaluation never touches a student's own collection.
EVALUATION_USER_ID = "evaluation-user"
EVALUATION_COURSE_ID = "evaluation-course"

#: The prompt the closed-book baseline is given.  It is deliberately plain:
#: the baseline must be a good closed-book answerer, so that the difference
#: between the two systems is the material and not the prompt.
BASELINE_SYSTEM = (
    "You are a knowledgeable assistant. Answer the question accurately and "
    "concisely."
)
BASELINE_PROMPT = "Question: {question}\n\nAnswer:"

#: The prompt the model judge uses to check a generated quiz question.
JUDGE_PROMPT = """You are checking a multiple-choice question that was generated \
from a student's study material.

Material:
\"\"\"
{material}
\"\"\"

Question: {question}
Options:
{options}
Marked correct answer: {marked}

Decide whether the marked answer is the correct one according to the material
and whether the other options are clearly wrong. Answer with JSON only:
{{"verdict": "correct" | "incorrect" | "ambiguous", "reason": "<one sentence>"}}
"""


# --------------------------------------------------------------------------
# The question set and the material
# --------------------------------------------------------------------------
@dataclass(frozen=True)
class EvaluationQuestion:
    """One question of the evaluation set.

    Attributes:
        id: the identifier of the question, unique inside the set.
        question: the question as the student would type it.
        scope: ``"in"`` for a question the material answers, ``"out"`` for
            one it does not.  An out-of-scope question has to be refused.
        source: the document the answer comes from (in-scope questions).
        reference: the passage that answers the question (in-scope).
        key_points: the terms a correct answer has to use.
    """

    id: str
    question: str
    scope: str
    source: str = ""
    reference: str = ""
    key_points: tuple[str, ...] = ()

    @property
    def is_in_scope(self) -> bool:
        return self.scope == "in"


@dataclass
class MaterialDocument:
    """One document of the material the evaluation runs against."""

    title: str
    pages: list[tuple[int, str]]
    file_type: str = "txt"

    @property
    def text(self) -> str:
        return "\n\n".join(text for _number, text in self.pages)


@dataclass
class Material:
    """The documents the evaluation is run against."""

    documents: list[MaterialDocument] = field(default_factory=list)
    source: str = ""

    @property
    def text(self) -> str:
        return "\n\n".join(document.text for document in self.documents)

    @property
    def words(self) -> set[str]:
        return set(tokenize(self.text))

    @property
    def page_count(self) -> int:
        return sum(len(document.pages) for document in self.documents)

    @property
    def titles(self) -> list[str]:
        return [document.title for document in self.documents]


def load_questions(path: str | Path) -> list[EvaluationQuestion]:
    """Read a question set from a JSON file.

    The file holds a list of questions, each with an ``id``, a ``question``,
    a ``scope`` (``"in"`` or ``"out"``), the ``source`` document, the
    ``reference`` passage and the ``key_points`` a correct answer has to
    cover.
    """
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    raw = data.get("questions", data) if isinstance(data, dict) else data

    questions: list[EvaluationQuestion] = []
    for entry in raw:
        scope = str(entry.get("scope", "in")).strip().lower()
        if scope not in {"in", "out"}:
            raise ValueError(
                f"Question {entry.get('id')!r} has the unknown scope {scope!r}."
            )
        questions.append(
            EvaluationQuestion(
                id=str(entry["id"]),
                question=str(entry["question"]).strip(),
                scope=scope,
                source=str(entry.get("source", "")).strip(),
                reference=str(entry.get("reference", "")).strip(),
                key_points=tuple(
                    str(point).strip() for point in entry.get("key_points", []) if str(point).strip()
                ),
            )
        )
    return questions


def load_corpus(directory: str | Path) -> Material:
    """Read the sample material: every ``.txt`` file is one document.

    The files are paginated exactly the way an uploaded text file is, so the
    evaluation sees the same page structure the tutor would.
    """
    from .extractors import extract_text

    directory = Path(directory)
    documents: list[MaterialDocument] = []
    for path in sorted(directory.glob("*.txt")):
        pages = extract_text(str(path), "txt")
        documents.append(
            MaterialDocument(
                title=path.stem.replace("_", " "),
                pages=[(number, text) for number, text in pages],
            )
        )
    return Material(documents=documents, source=str(directory))


def load_course_material(course) -> Material:
    """Read the material of a course out of the database.

    The page text is stored with every document, so the material can be
    re-indexed for a sweep without touching the student's own collection.
    """
    from apps.documents.models import DocumentPage

    documents: list[MaterialDocument] = []
    for document in course.documents.select_related("owner").all():
        pages = [
            (page.page_number, page.text)
            for page in DocumentPage.objects.filter(document=document).order_by("page_number")
        ]
        if not pages:
            continue
        documents.append(
            MaterialDocument(
                title=document.title,
                pages=pages,
                file_type=document.file_type,
            )
        )
    return Material(documents=documents, source=f"course {course.code}")


# --------------------------------------------------------------------------
# Scoring
# --------------------------------------------------------------------------
def content_words(text: str) -> set[str]:
    """The meaningful words of a text, as a set."""
    return set(tokenize(text or ""))


def _word_present(word: str, words: set[str]) -> bool:
    """Is a word in the set, allowing for a different word ending?

    A rubric that demands the exact form of a word is a rubric that fails on
    "refuse" against "refused".  Two words count as the same when one is the
    beginning of the other and they differ by at most three characters, which
    covers the regular English endings without matching unrelated words.
    """
    if word in words:
        return True
    if len(word) < 4:
        return False
    for candidate in words:
        if len(candidate) < 4:
            continue
        if abs(len(candidate) - len(word)) > 3:
            continue
        if candidate.startswith(word) or word.startswith(candidate):
            return True
    return False


def key_point_coverage(answer: str, key_points: Sequence[str]) -> float:
    """The share of the key points the answer contains.

    A key point counts as covered when the answer uses its terms.  A key
    point of two words has to be there in full; a longer one may miss a
    single word, because the same fact is often written with a synonym.

    Args:
        answer: the answer to check.
        key_points: the terms a correct answer has to use.

    Returns:
        A score in ``[0, 1]``.
    """
    if not key_points:
        return 0.0
    answer_words = content_words(answer)
    if not answer_words:
        return 0.0

    covered = 0
    for point in key_points:
        words = content_words(point)
        if not words:
            continue
        required = len(words) if len(words) <= 2 else len(words) - 1
        found = sum(1 for word in words if _word_present(word, answer_words))
        if found >= required:
            covered += 1
    return covered / len(key_points)


def grounded_ratio(answer: str, material_words: set[str]) -> float:
    """The share of the answer's words that also occur in the material.

    This is the numerical form of "the answer came from the material": an
    answer about something the material never mentions scores low, which is
    exactly the behaviour a grounded system is supposed to prevent.
    """
    words = content_words(answer)
    if not words:
        return 0.0
    return len(words & material_words) / len(words)


# --------------------------------------------------------------------------
# Running the questions
# --------------------------------------------------------------------------
@dataclass
class AnswerRecord:
    """What one question produced."""

    question_id: str
    scope: str
    status: str
    question: str = ""
    answer: str = ""
    top_similarity: float = 0.0
    latency_ms: int = 0
    coverage: float = 0.0
    correct: bool = False
    contract_class: str = ""
    retrieval_hit: bool | None = None
    grounded_ratio: float = 0.0
    cited_documents: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "question_id": self.question_id,
            "scope": self.scope,
            "status": self.status,
            "question": self.question,
            "top_similarity": round(self.top_similarity, 4),
            "latency_ms": self.latency_ms,
            "coverage": round(self.coverage, 4),
            "correct": self.correct,
            "contract_class": self.contract_class,
            "retrieval_hit": self.retrieval_hit,
            "grounded_ratio": round(self.grounded_ratio, 4),
            "cited_documents": self.cited_documents,
            "answer": self.answer,
        }


class TunableRAGService(RAGService):
    """A RAG service whose refusal threshold can be set for a run.

    The threshold is what the sweep over the refusal behaviour turns, so it
    has to be settable without changing the settings of the whole project.
    """

    def __init__(self, *args, threshold: float | None = None, **kwargs):
        super().__init__(*args, **kwargs)
        self._threshold = threshold

    @property
    def threshold(self) -> float:
        if self._threshold is not None:
            return float(self._threshold)
        return super().threshold


def retrieval_hit(chunks: Sequence[RetrievedChunk], key_points: Sequence[str]) -> bool | None:
    """Did the retrieved passages contain the answer?

    The passages are checked against the key points of the question: a hit
    means the material that answers the question was retrieved, whatever the
    model did with it afterwards.

    Returns:
        ``True`` or ``False``, or ``None`` when the question has no key
        points to check against.
    """
    if not key_points:
        return None
    best = max(
        (key_point_coverage(chunk.text, key_points) for chunk in chunks),
        default=0.0,
    )
    return best >= HIT_COVERAGE


class EvaluationRunner:
    """Runs a question set against a prepared vector store."""

    def __init__(
        self,
        *,
        rag: RAGService,
        questions: Sequence[EvaluationQuestion],
        material: Material,
        top_k: int | None = None,
        user_id: str = EVALUATION_USER_ID,
        course_id: str = EVALUATION_COURSE_ID,
        answer_style: str = "simple",
    ):
        self.rag = rag
        self.questions = list(questions)
        self.material = material
        self.top_k = top_k
        self.user_id = user_id
        self.course_id = course_id
        self.answer_style = answer_style
        self._material_words = material.words

    def run(self) -> list[AnswerRecord]:
        """Answer every question and score the answer."""
        records: list[AnswerRecord] = []
        for question in self.questions:
            records.append(self.run_one(question))
        return records

    def run_one(self, question: EvaluationQuestion) -> AnswerRecord:
        """Answer one question and score it."""
        started = time.perf_counter()
        try:
            answer = self.rag.answer_question(
                question.question,
                user_id=self.user_id,
                course_id=self.course_id,
                answer_style=self.answer_style,
                top_k=self.top_k,
            )
        except Exception as exc:  # noqa: BLE001 - a failure is a result, not a crash
            logger.warning("The evaluation could not answer %s: %s", question.id, exc)
            return AnswerRecord(
                question_id=question.id,
                scope=question.scope,
                status="error",
                question=question.question,
                answer="",
                latency_ms=int((time.perf_counter() - started) * 1000),
                contract_class="error",
            )

        elapsed = int((time.perf_counter() - started) * 1000)
        coverage = (
            key_point_coverage(answer.answer, question.key_points)
            if question.is_in_scope
            else 0.0
        )
        is_correct = (
            question.is_in_scope
            and answer.status == "grounded"
            and coverage >= CORRECT_COVERAGE
        )
        if answer.status == "not_found":
            contract_class = "refusal"
        elif answer.status == "error":
            contract_class = "error"
        elif question.is_in_scope:
            contract_class = "correct" if is_correct else "wrong"
        else:
            contract_class = "fabricated"
        return AnswerRecord(
            question_id=question.id,
            scope=question.scope,
            status=answer.status,
            question=question.question,
            answer=answer.answer,
            top_similarity=answer.top_similarity,
            latency_ms=answer.latency_ms or elapsed,
            coverage=coverage,
            correct=is_correct,
            contract_class=contract_class,
            retrieval_hit=retrieval_hit(answer.chunks, question.key_points),
            grounded_ratio=grounded_ratio(answer.answer, self._material_words),
            cited_documents=sorted(
                {chunk.document_title for chunk in answer.chunks}
            ),
        )


def run_baseline(
    client,
    questions: Sequence[EvaluationQuestion],
    material: Material,
) -> list[AnswerRecord]:
    """Answer the same questions with the model alone, without any material.

    This is the closed-book baseline the RAG pipeline is compared against.
    """
    material_words = material.words
    records: list[AnswerRecord] = []

    for question in questions:
        started = time.perf_counter()
        try:
            answer = client.generate(
                BASELINE_PROMPT.format(question=question.question),
                system_instruction=BASELINE_SYSTEM,
                temperature=0.3,
                max_output_tokens=2048,
            )
        except Exception as exc:  # noqa: BLE001 - a failure is a result, not a crash
            logger.warning("The baseline could not answer %s: %s", question.id, exc)
            records.append(
                AnswerRecord(
                    question_id=question.id,
                    scope=question.scope,
                    status="error",
                    question=question.question,
                    latency_ms=int((time.perf_counter() - started) * 1000),
                )
            )
            continue

        answer = (answer or "").strip()
        coverage = (
            key_point_coverage(answer, question.key_points) if question.is_in_scope else 0.0
        )
        records.append(
            AnswerRecord(
                question_id=question.id,
                scope=question.scope,
                status="grounded" if answer else "not_found",
                question=question.question,
                answer=answer,
                top_similarity=0.0,
                latency_ms=int((time.perf_counter() - started) * 1000),
                coverage=coverage,
                correct=(
                    question.is_in_scope
                    and coverage >= CORRECT_COVERAGE
                ),
                retrieval_hit=None,
                grounded_ratio=grounded_ratio(answer, material_words),
            )
        )
    return records


# --------------------------------------------------------------------------
# Metrics
# --------------------------------------------------------------------------
@dataclass
class Metrics:
    """The numbers one configuration produced."""

    total: int = 0
    in_scope: int = 0
    out_scope: int = 0
    answered: int = 0
    refused: int = 0
    errors: int = 0
    correct: int = 0
    accuracy: float = 0.0
    contract_score: float = 0.0
    fabrication_count: int = 0
    wrong_answer_count: int = 0
    wrong_answer_rate: float = 0.0
    incomplete: int = 0
    incomplete_rate: float = 0.0
    retrieval_hits: int = 0
    retrieval_hit_rate: float = 0.0
    refused_out_of_scope: int = 0
    refusal_accuracy: float = 0.0
    false_refusals: int = 0
    false_refusal_rate: float = 0.0
    grounded_ratio: float = 0.0
    mean_latency_ms: float = 0.0
    median_latency_ms: float = 0.0
    mean_top_similarity: float = 0.0

    def to_dict(self) -> dict:
        data = dict(self.__dict__)
        for key, value in data.items():
            if isinstance(value, float):
                data[key] = round(value, 4)
        return data


def compute_metrics(records: Sequence[AnswerRecord]) -> Metrics:
    """Turn the answers of one run into the numbers the report shows."""
    metrics = Metrics(total=len(records))

    in_scope = [record for record in records if record.scope == "in"]
    out_scope = [record for record in records if record.scope == "out"]
    metrics.in_scope = len(in_scope)
    metrics.out_scope = len(out_scope)

    metrics.answered = sum(1 for record in records if record.status == "grounded")
    metrics.refused = sum(1 for record in records if record.status == "not_found")
    metrics.errors = sum(1 for record in records if record.status == "error")
    metrics.correct = sum(1 for record in records if record.correct)
    metrics.fabrication_count = sum(
        1 for record in records if record.contract_class == "fabricated"
    )
    metrics.wrong_answer_count = sum(
        1 for record in records if record.contract_class == "wrong"
    )
    total = len(records) or 1
    good = sum(
        1 for record in records
        if record.contract_class in ("correct", "refusal")
    )
    metrics.contract_score = good / total
    if metrics.answered:
        metrics.wrong_answer_rate = metrics.wrong_answer_count / metrics.answered

    hits = [record.retrieval_hit for record in in_scope if record.retrieval_hit is not None]
    metrics.retrieval_hits = sum(1 for hit in hits if hit)

    metrics.refused_out_of_scope = sum(
        1 for record in out_scope if record.status == "not_found"
    )
    metrics.false_refusals = sum(
        1 for record in in_scope if record.status == "not_found"
    )

    latencies = [record.latency_ms for record in records if record.latency_ms]
    similarities = [
        record.top_similarity for record in records if record.top_similarity
    ]
    grounded = [record.grounded_ratio for record in records if record.answer]

    if in_scope:
        metrics.accuracy = metrics.correct / len(in_scope)
        metrics.false_refusal_rate = metrics.false_refusals / len(in_scope)
        metrics.incomplete = sum(
            1
            for record in in_scope
            if record.status == "grounded" and not record.correct
        )
        metrics.incomplete_rate = metrics.incomplete / len(in_scope)
        if hits:
            metrics.retrieval_hit_rate = metrics.retrieval_hits / len(hits)
    if out_scope:
        metrics.refusal_accuracy = metrics.refused_out_of_scope / len(out_scope)
    if latencies:
        metrics.mean_latency_ms = statistics.fmean(latencies)
        metrics.median_latency_ms = statistics.median(latencies)
    if similarities:
        metrics.mean_top_similarity = statistics.fmean(similarities)
    if grounded:
        metrics.grounded_ratio = statistics.fmean(grounded)

    return metrics


# --------------------------------------------------------------------------
# The sweeps
# --------------------------------------------------------------------------
def sweep_thresholds(
    records: Sequence[AnswerRecord],
    thresholds: Sequence[float],
) -> list[dict]:
    """Replay the recorded answers against a range of refusal thresholds.

    The retrieval does not depend on the threshold, so the answers of one run
    can be replayed: a question whose best passage scored below the threshold
    would have been refused, and one that scored above it would have been
    answered.

    A question the *model* refused stays refused at every threshold, so the
    sweep is conservative - it never claims a lower threshold would have
    produced an answer that the model did not produce.
    """
    in_scope = [record for record in records if record.scope == "in"]
    out_scope = [record for record in records if record.scope == "out"]

    rows: list[dict] = []
    for threshold in thresholds:
        answered = 0
        correct = 0
        false_refusals = 0
        for record in in_scope:
            if record.status != "grounded" or record.top_similarity < threshold:
                false_refusals += 1
                continue
            answered += 1
            correct += 1 if record.correct else 0

        refused_out = 0
        for record in out_scope:
            if record.status == "grounded" and record.top_similarity >= threshold:
                continue
            refused_out += 1

        accuracy = correct / len(in_scope) if in_scope else 0.0
        refusal_accuracy = refused_out / len(out_scope) if out_scope else 0.0
        rows.append(
            {
                "threshold": round(float(threshold), 4),
                "answered_in_scope": answered,
                "correct_in_scope": correct,
                "accuracy": round(accuracy, 4),
                "false_refusals": false_refusals,
                "refused_out_of_scope": refused_out,
                "refusal_accuracy": round(refusal_accuracy, 4),
                "balanced": round((accuracy + refusal_accuracy) / 2, 4),
            }
        )
    return rows


def best_threshold(rows: Sequence[dict]) -> dict | None:
    """The threshold with the best balance between answering and refusing."""
    if not rows:
        return None
    return max(rows, key=lambda row: (row["balanced"], row["accuracy"]))


def summarise_run(records: Sequence[AnswerRecord], in_scope: int) -> dict:
    """Summarise a run in the shape the sweep tables use.

    The retrieval-only sweep and the full sweep put their numbers in the
    same shape, so both can be rendered by the same table.
    """
    similarities = [record.top_similarity for record in records if record.top_similarity]
    latencies = [record.latency_ms for record in records]
    hits = [record.retrieval_hit for record in records if record.retrieval_hit is not None]
    hit_count = sum(1 for hit in hits if hit)
    correct = sum(1 for record in records if record.correct)

    return {
        "questions": len(records),
        "in_scope": in_scope,
        "retrieval_hits": hit_count,
        "retrieval_hit_rate": round(hit_count / len(hits), 4) if hits else 0.0,
        "mean_top_similarity": (
            round(statistics.fmean(similarities), 4) if similarities else 0.0
        ),
        "mean_latency_ms": round(statistics.fmean(latencies), 1) if latencies else 0.0,
        "correct": correct,
        "accuracy": round(correct / in_scope, 4) if in_scope else 0.0,
    }


def evaluate_retrieval(
    *,
    rag: RAGService,
    questions: Sequence[EvaluationQuestion],
    top_k: int | None = None,
    user_id: str = EVALUATION_USER_ID,
    course_id: str = EVALUATION_COURSE_ID,
) -> dict:
    """Measure the retrieval alone, without generating an answer.

    The sweeps over the chunk size and the number of retrieved passages use
    this: the hit rate and the similarity show what the retrieval does, and
    they cost one embedding per question instead of one answer.
    """
    in_scope = [question for question in questions if question.is_in_scope]
    hits = 0
    similarities: list[float] = []
    latencies: list[int] = []

    for question in questions:
        search = rag.search(
            question.question,
            user_id=user_id,
            course_id=course_id,
            top_k=top_k,
        )
        similarities.append(search.top_similarity)
        latencies.append(search.latency_ms)
        if question.is_in_scope and retrieval_hit(search.chunks, question.key_points):
            hits += 1

    return {
        "questions": len(questions),
        "in_scope": len(in_scope),
        "retrieval_hits": hits,
        "retrieval_hit_rate": round(hits / len(in_scope), 4) if in_scope else 0.0,
        "mean_top_similarity": round(statistics.fmean(similarities), 4) if similarities else 0.0,
        "mean_latency_ms": round(statistics.fmean(latencies), 1) if latencies else 0.0,
    }


# --------------------------------------------------------------------------
# Quiz quality
# --------------------------------------------------------------------------
@dataclass
class QuizQuestionVerdict:
    """The verdict on one generated quiz question."""

    question: str
    verdict: str
    reason: str

    def to_dict(self) -> dict:
        return {
            "question": self.question,
            "verdict": self.verdict,
            "reason": self.reason,
        }


@dataclass
class QuizQuality:
    """How many of the generated quiz questions are wrong."""

    sampled: int = 0
    incorrect: int = 0
    ambiguous: int = 0
    correct: int = 0
    judge: str = ""
    verdicts: list[QuizQuestionVerdict] = field(default_factory=list)

    @property
    def error_rate(self) -> float:
        """The share of the sampled questions that are wrong."""
        return self.incorrect / self.sampled if self.sampled else 0.0

    @property
    def defect_rate(self) -> float:
        """The share that are wrong *or* ambiguous."""
        return (self.incorrect + self.ambiguous) / self.sampled if self.sampled else 0.0

    def to_dict(self) -> dict:
        return {
            "sampled": self.sampled,
            "correct": self.correct,
            "incorrect": self.incorrect,
            "ambiguous": self.ambiguous,
            "error_rate": round(self.error_rate, 4),
            "defect_rate": round(self.defect_rate, 4),
            "judge": self.judge,
            "verdicts": [verdict.to_dict() for verdict in self.verdicts],
        }


def lexical_judge(
    question,
    options: Sequence[str],
    correct_index: int,
    material_words: set[str],
) -> QuizQuestionVerdict:
    """Check a generated question against the material without a model.

    The check is lexical: the marked answer has to be the option the material
    supports best.  It cannot tell whether the marked answer is *true*, only
    whether it is the one the material backs up, so it is a proxy - and the
    report says so.
    """
    if not options or not 0 <= correct_index < len(options):
        return QuizQuestionVerdict(
            question=getattr(question, "question", str(question)),
            verdict="incorrect",
            reason="The question has no usable options.",
        )

    supports = {
        index: grounded_ratio(option, material_words) for index, option in enumerate(options)
    }
    marked = supports[correct_index]
    others = [value for index, value in supports.items() if index != correct_index]
    best_other = max(others, default=0.0)

    if marked < best_other:
        return QuizQuestionVerdict(
            question=question.question,
            verdict="incorrect",
            reason=(
                "Another option is supported by the material at least as well as "
                "the marked answer."
            ),
        )
    if marked == 0.0:
        return QuizQuestionVerdict(
            question=question.question,
            verdict="incorrect",
            reason="The marked answer does not occur in the material at all.",
        )
    return QuizQuestionVerdict(
        question=question.question,
        verdict="correct",
        reason="The marked answer is the option the material supports best.",
    )


def model_judge(client, question, options: Sequence[str], correct_index: int, material: str) -> QuizQuestionVerdict:
    """Ask a model whether a generated question is correct."""
    prompt = JUDGE_PROMPT.format(
        material=material[:12000],
        question=question.question,
        options="\n".join(
            f"{chr(65 + index)}. {option}" for index, option in enumerate(options)
        ),
        marked=chr(65 + correct_index),
    )
    try:
        data = client.generate_structured(
            prompt,
            schema={
                "type": "object",
                "properties": {
                    "verdict": {"type": "string", "enum": ["correct", "incorrect", "ambiguous"]},
                    "reason": {"type": "string"},
                },
                "required": ["verdict", "reason"],
            },
        )
    except Exception as exc:  # noqa: BLE001 - a failure is a result, not a crash
        logger.warning("The judge could not check a generated question: %s", exc)
        return QuizQuestionVerdict(
            question=question.question,
            verdict="ambiguous",
            reason=f"The judge could not be run: {exc}",
        )

    verdict = str(data.get("verdict", "ambiguous")).strip().lower()
    if verdict not in {"correct", "incorrect", "ambiguous"}:
        verdict = "ambiguous"
    return QuizQuestionVerdict(
        question=question.question,
        verdict=verdict,
        reason=str(data.get("reason", "")).strip(),
    )


def check_quiz_questions(
    questions,
    material: Material,
    *,
    judge: str = "lexical",
    client=None,
) -> QuizQuality:
    """Judge the generated quiz questions and work out the error rate.

    Args:
        questions: the generated questions.
        material: the material they were generated from.
        judge: ``"lexical"`` for the offline check, ``"model"`` to ask a
            model.
        client: the client used by the model judge.
    """
    report = QuizQuality(sampled=len(questions), judge=judge)
    material_words = material.words

    for question in questions:
        if judge == "model" and client is not None:
            verdict = model_judge(
                client, question, question.options, question.correct_index, material.text
            )
        else:
            verdict = lexical_judge(
                question, question.options, question.correct_index, material_words
            )
        report.verdicts.append(verdict)
        if verdict.verdict == "correct":
            report.correct += 1
        elif verdict.verdict == "incorrect":
            report.incorrect += 1
        else:
            report.ambiguous += 1

    return report


# --------------------------------------------------------------------------
# Building the index
# --------------------------------------------------------------------------
def build_index(
    material: Material,
    *,
    client,
    store: VectorStore,
    chunk_size: int | None = None,
    overlap: int | None = None,
    user_id: str = EVALUATION_USER_ID,
    course_id: str = EVALUATION_COURSE_ID,
) -> int:
    """Chunk the material and write its vectors into ``store``.

    The index is built exactly the way the document pipeline builds it, so
    the evaluation measures the same pipeline the students use.
    """
    from apps.core.utils import stable_id

    from .chunking import chunk_document

    written = 0
    for number, document in enumerate(material.documents, start=1):
        chunks = chunk_document(
            document.pages, chunk_size=chunk_size, overlap=overlap
        )
        if not chunks:
            continue
        vectors = client.embed_documents([chunk.text for chunk in chunks])
        ids = [
            stable_id(number, chunk.index, chunk.page_number, chunk.char_start)
            for chunk in chunks
        ]
        metadatas = [
            build_metadata(
                user_id=user_id,
                course_id=course_id,
                document_id=str(number),
                document_title=document.title,
                page_number=chunk.page_number,
                page_label="Page",
                chunk_index=chunk.index,
                file_type=document.file_type,
            )
            for chunk in chunks
        ]
        written += store.upsert(
            ids=ids,
            embeddings=vectors,
            documents=[chunk.text for chunk in chunks],
            metadatas=metadatas,
        )
    return written


# --------------------------------------------------------------------------
# The report
# --------------------------------------------------------------------------
def _reference_is_in_material(question: EvaluationQuestion, material: Material) -> bool:
    """Is the passage that answers the question really in the material?

    The material is normalised before the comparison, because the pages are
    normalised when the text is extracted and the reference passage is
    copied by hand.
    """
    from apps.core.utils import normalize_whitespace

    if not question.reference:
        return False
    reference = normalize_whitespace(question.reference).lower()
    return any(
        reference in normalize_whitespace(document.text).lower()
        for document in material.documents
    )


def build_report(
    *,
    material: Material,
    questions: Sequence[EvaluationQuestion],
    configuration: dict,
    rag_metrics: Metrics,
    rag_records: Sequence[AnswerRecord],
    baseline_metrics: Metrics | None,
    baseline_records: Sequence[AnswerRecord] | None,
    baseline_note: str = "",
    threshold_rows: Sequence[dict] = (),
    sweep: dict | None = None,
    quiz_quality: QuizQuality | None = None,
    provider: dict | None = None,
) -> dict:
    """Collect everything the report shows into one dictionary."""
    applicable = [
        question
        for question in questions
        if question.is_in_scope and _reference_is_in_material(question, material)
    ]

    report = {
        "provider": provider or {},
        "material": {
            "source": material.source,
            "documents": material.titles,
            "pages": material.page_count,
            "characters": len(material.text),
        },
        "question_set": {
            "total": len(questions),
            "in_scope": sum(1 for question in questions if question.is_in_scope),
            "out_of_scope": sum(1 for question in questions if not question.is_in_scope),
            "reference_found_in_material": len(applicable),
        },
        "configuration": configuration,
        "rag": rag_metrics.to_dict(),
        "answers": [record.to_dict() for record in rag_records],
    }

    if baseline_metrics is not None:
        report["baseline"] = baseline_metrics.to_dict()
        report["baseline_answers"] = [
            record.to_dict() for record in (baseline_records or [])
        ]
    else:
        report["baseline"] = {"available": False, "reason": baseline_note}

    if baseline_metrics is not None:
        report["comparison"] = {
            "accuracy_rag": rag_metrics.accuracy,
            "accuracy_baseline": baseline_metrics.accuracy,
            "accuracy_gain": round(
                rag_metrics.accuracy - baseline_metrics.accuracy, 4
            ),
            "refusal_accuracy_rag": rag_metrics.refusal_accuracy,
            "refusal_accuracy_baseline": baseline_metrics.refusal_accuracy,
            "refusal_gain": round(
                rag_metrics.refusal_accuracy - baseline_metrics.refusal_accuracy, 4
            ),
            "grounded_ratio_rag": rag_metrics.grounded_ratio,
            "grounded_ratio_baseline": baseline_metrics.grounded_ratio,
            "latency_rag_ms": rag_metrics.mean_latency_ms,
            "latency_baseline_ms": baseline_metrics.mean_latency_ms,
        }

    if threshold_rows:
        report["threshold_sweep"] = list(threshold_rows)
        best = best_threshold(threshold_rows)
        if best:
            report["best_threshold"] = best

    if sweep:
        report["sweep"] = sweep

    if quiz_quality is not None:
        report["quiz_quality"] = quiz_quality.to_dict()

    return report


def _cell(text: str) -> str:
    """Put a text safely into a Markdown table cell."""
    return str(text).replace("|", "\\|").replace("\n", " ")


def _sweep_value(key: str, value) -> str:
    """Format one value of a sweep table."""
    if not isinstance(value, float):
        return str(value)
    if key.endswith("_rate") or key == "accuracy":
        return f"{value:.0%}"
    if key.endswith("_ms"):
        return f"{value:.1f}"
    return f"{value:.3f}"


def render_markdown(report: dict) -> str:
    """Render the report as a Markdown document."""
    provider = report.get("provider", {})
    material = report.get("material", {})
    questions = report.get("question_set", {})
    configuration = report.get("configuration", {})
    rag = report.get("rag", {})
    baseline = report.get("baseline", {})
    lines: list[str] = []

    lines.append("# StudyMate AI — evaluation report")
    lines.append("")
    lines.append(f"Provider: **{provider.get('mode', 'unknown')}** "
                 f"({provider.get('text_model', 'n/a')})")
    lines.append("")
    lines.append("## The material")
    lines.append("")
    lines.append(f"- Source: `{material.get('source', 'n/a')}`")
    lines.append(f"- Documents: {', '.join(material.get('documents', [])) or 'none'}")
    lines.append(f"- Pages: {material.get('pages', 0)}, "
                 f"characters: {material.get('characters', 0)}")
    lines.append("")

    lines.append("## The question set")
    lines.append("")
    lines.append(f"- Questions: {questions.get('total', 0)} "
                 f"({questions.get('in_scope', 0)} in scope, "
                 f"{questions.get('out_of_scope', 0)} out of scope)")
    lines.append(f"- In-scope questions whose reference passage was found in the "
                 f"material: {questions.get('reference_found_in_material', 0)}")
    lines.append("")

    lines.append("## Configuration")
    lines.append("")
    for key, value in configuration.items():
        lines.append(f"- {key}: {value}")
    lines.append("")

    lines.append("## Results")
    lines.append("")
    has_baseline = baseline.get("available") is not False
    if has_baseline:
        lines.append("| Metric | RAG | Plain LLM |")
        lines.append("|---|---|---|")
    else:
        lines.append("| Metric | RAG |")
        lines.append("|---|---|")

    def row(label: str, key: str, formatter=lambda value: value) -> None:
        rag_value = formatter(rag.get(key))
        if not has_baseline:
            lines.append(f"| {label} | {rag_value} |")
        else:
            lines.append(f"| {label} | {rag_value} | {formatter(baseline.get(key))} |")

    row("Answer correctness (in scope)", "accuracy", lambda v: f"{v:.0%}" if v is not None else "-")
    row("Answered but incomplete (in scope)", "incomplete_rate", lambda v: f"{v:.0%}" if v is not None else "-")
    row("Retrieval hit rate", "retrieval_hit_rate", lambda v: f"{v:.0%}" if v is not None else "-")
    row("Refusal accuracy (out of scope)", "refusal_accuracy", lambda v: f"{v:.0%}" if v is not None else "-")
    row("False refusal rate (in scope)", "false_refusal_rate", lambda v: f"{v:.0%}" if v is not None else "-")
    row("Groundedness", "grounded_ratio", lambda v: f"{v:.0%}" if v is not None else "-")
    row("Mean response time", "mean_latency_ms", lambda v: f"{v:.0f} ms" if v is not None else "-")
    row("Median response time", "median_latency_ms", lambda v: f"{0 if v is None else v:.0f} ms")
    lines.append("")
    if not has_baseline:
        lines.append(
            f"The plain LLM baseline was not run: {baseline.get('reason', 'no reason given')}."
        )
        lines.append("")

    answers = report.get("answers") or []
    misses = [
        record for record in answers
        if record.get("scope") == "in" and not record.get("correct")
    ]
    leaks = [
        record for record in answers
        if record.get("scope") == "out" and record.get("status") == "grounded"
    ]
    if misses or leaks:
        lines.append("## Where the pipeline fell short")
        lines.append("")
        if misses:
            lines.append(
                f"### The in-scope questions that were not answered correctly ({len(misses)})"
            )
            lines.append("")
            lines.append("| Question | Status | Similarity | Key points covered |")
            lines.append("|---|---|---|---|")
            for record in misses:
                lines.append(
                    f"| {_cell(record.get('question', ''))} | {record.get('status', '')} | "
                    f"{record.get('top_similarity', 0):.2f} | "
                    f"{record.get('coverage', 0):.0%} |"
                )
            lines.append("")
        if leaks:
            lines.append(
                f"### The out-of-scope questions that were answered ({len(leaks)})"
            )
            lines.append("")
            lines.append("| Question | Similarity |")
            lines.append("|---|---|")
            for record in leaks:
                lines.append(
                    f"| {_cell(record.get('question', ''))} | "
                    f"{record.get('top_similarity', 0):.2f} |"
                )
            lines.append("")

    comparison = report.get("comparison")
    if comparison:
        lines.append("## What the comparison says")
        lines.append("")
        lines.append(
            f"- Answer correctness: {comparison['accuracy_rag']:.0%} with the material "
            f"against {comparison['accuracy_baseline']:.0%} without it "
            f"({comparison['accuracy_gain']:+.0%})."
        )
        lines.append(
            f"- Refusal accuracy on the out-of-scope questions: "
            f"{comparison['refusal_accuracy_rag']:.0%} against "
            f"{comparison['refusal_accuracy_baseline']:.0%} "
            f"({comparison['refusal_gain']:+.0%})."
        )
        lines.append(
            f"- Groundedness: {comparison['grounded_ratio_rag']:.0%} of the answer's "
            f"words come from the material, against "
            f"{comparison['grounded_ratio_baseline']:.0%} for the baseline."
        )
        lines.append(
            f"- Response time: {comparison['latency_rag_ms']:.0f} ms with retrieval "
            f"against {comparison['latency_baseline_ms']:.0f} ms without it."
        )
        lines.append("")

    rows = report.get("threshold_sweep")
    if rows:
        lines.append("## The refusal threshold")
        lines.append("")
        lines.append("| Threshold | Answered | Correct | Accuracy | False refusals | Refused (out of scope) | Balanced |")
        lines.append("|---|---|---|---|---|---|---|")
        best = report.get("best_threshold", {})
        for row in rows:
            marker = " **<-**" if row["threshold"] == best.get("threshold") else ""
            lines.append(
                f"| {row['threshold']:.2f}{marker} | {row['answered_in_scope']} | "
                f"{row['correct_in_scope']} | {row['accuracy']:.0%} | "
                f"{row['false_refusals']} | {row['refused_out_of_scope']} | "
                f"{row['balanced']:.0%} |"
            )
        lines.append("")
        if best:
            lines.append(
                f"The best balance between answering and refusing is at a threshold of "
                f"**{best['threshold']:.2f}** "
                f"({best['accuracy']:.0%} correct, {best['refusal_accuracy']:.0%} of the "
                f"out-of-scope questions refused)."
            )
            lines.append("")

    sweep = report.get("sweep")
    if sweep:
        for name, entries in sweep.items():
            if not entries:
                continue
            title = name.replace("_", " ")
            keys = [key for key in entries[0] if key != name]
            lines.append(f"## The sweep over the {title}")
            lines.append("")
            lines.append(
                "| " + title + " | "
                + " | ".join(key.replace("_", " ") for key in keys)
                + " |"
            )
            lines.append("|---|" + "---|" * (len(keys) + 1))
            for entry in entries:
                values = " | ".join(
                    _sweep_value(key, entry.get(key)) for key in keys
                )
                lines.append(f"| {entry.get(name, '')} | {values} |")
            lines.append("")

    quiz = report.get("quiz_quality")
    if quiz:
        lines.append("## The quality of the generated questions")
        lines.append("")
        lines.append(f"- Judge: {quiz.get('judge', 'n/a')}")
        lines.append(f"- Sampled questions: {quiz.get('sampled', 0)}")
        lines.append(f"- Wrong: {quiz.get('incorrect', 0)} "
                     f"(error rate {quiz.get('error_rate', 0):.0%})")
        lines.append(f"- Ambiguous: {quiz.get('ambiguous', 0)}")
        lines.append("")
        if provider.get("mode") != "gemini":
            lines.append(
                "This number has to be read with care: the questions were made by "
                "the extractive fallback, which builds every option out of the "
                "material, and the correct option is by construction a sentence "
                "of the material. A judge that checks the options against the "
                "material therefore finds almost nothing wrong. The error rate "
                "is only meaningful with a generative provider."
            )
            lines.append("")

    lines.append("## Limitations")
    lines.append("")
    lines.append(
        "- The correctness rubric counts the key points an answer contains. It "
        "measures whether the answer carries the facts of the material, not "
        "whether the wording is elegant."
    )
    if provider.get("mode") != "gemini":
        lines.append(
            "- The run was made with the local fallback provider, which is "
            "extractive and not a language model. The numbers describe the "
            "retrieval and the refusal behaviour; the comparison with a "
            "generative baseline needs a Gemini key."
        )
    lines.append(
        "- The threshold sweep replays the recorded answers. A question the "
        "model itself refused stays refused at every threshold, so the sweep "
        "is conservative."
    )
    lines.append(
        "- The refusal heuristic reads the words of the answer. The extractive "
        "fallback quotes the material, so a passage that talks about refusing "
        "is not mistaken for a refusal; the price is that the fallback can "
        "only refuse through the similarity threshold, never on its own."
    )
    lines.append(
        "- The number of the questions that were answered but did not carry "
        "enough of the key points is reported separately from the correct "
        "answers, because the difference between the two is the part of the "
        "pipeline that still has to be worked on."
    )
    lines.append("")
    return "\n".join(lines)
