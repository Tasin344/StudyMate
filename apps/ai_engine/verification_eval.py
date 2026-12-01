"""Evaluation of the self-checking tutor (RQ2).

Two questions are measured:

1. **Detection.**  How well does the verifier flag the sentences of a tutor
   answer that the material does not back?  A labelled set
   (``evaluation/verification_set.json``) holds tutor-style answers over the
   sample corpus with planted unsupported, contradicted and partly supported
   sentences next to correct ones.  "Flagged" (unsupported or contradicted)
   is the positive class; precision, recall and F1 are reported for the
   deterministic judge (always) and for the LLM judge (when a model is
   configured), together with the four-way verdict accuracy.
2. **Strict mode.**  How faithful are the answers with and without strict
   mode?  Faithfulness is the supported share of an answer's sentences
   (partly supported = 0.5).  On the labelled set it is computed from the
   gold labels of the sentences strict mode keeps; on real tutor answers
   (``--live-answers N``, needs a model) it is the judge's grounding score
   before and after strict mode.

Every answer is judged against the pages of its source document, so the
numbers measure the verifier and not the retrieval.  The LLM judge sees the
claims of several answers about the same document in one call (the tutor
sends one call per answer) to stay within the free models' rate limits.
"""

from __future__ import annotations

import hashlib
import json
import logging
import statistics
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Sequence

from . import verification as v

logger = logging.getLogger("studymate.ai")

GOLD_WEIGHT = {v.SUPPORTED: 1.0, v.PARTIAL: 0.5, v.UNSUPPORTED: 0.0, v.CONTRADICTED: 0.0}


@dataclass
class LabelledAnswer:
    id: str
    question_id: str
    source: str
    language: str
    labels: list[str]
    sentences: list[str]

    @property
    def text(self) -> str:
        return " ".join(self.sentences)


def load_verification_set(path: str | Path) -> list[LabelledAnswer]:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    answers = []
    for entry in data.get("answers", data) if isinstance(data, dict) else data:
        labels = [str(s["label"]) for s in entry["sentences"]]
        unknown = set(labels) - set(GOLD_WEIGHT)
        if unknown:
            raise ValueError(f"Answer {entry.get('id')!r} has unknown labels {sorted(unknown)}.")
        answers.append(LabelledAnswer(
            id=str(entry["id"]), question_id=str(entry["question_id"]), source=str(entry["source"]),
            language=str(entry.get("language", "en")), labels=labels,
            sentences=[str(s["text"]).strip() for s in entry["sentences"]],
        ))
    return answers


def alignment_problems(answers: Sequence[LabelledAnswer]) -> list[str]:
    """Answers whose checked claims are not exactly the labelled sentences."""
    problems = []
    for answer in answers:
        claims = [c.text for c in v.split_claims(answer.text) if c.checkable]
        if claims != answer.sentences:
            problems.append(f"{answer.id}: the verifier splits it into {len(claims)} claims, not {len(answer.sentences)}.")
    return problems


def source_chunks(material, title: str) -> list[dict]:
    """The pages of one corpus document, shaped like retrieved chunks."""
    for document in material.documents:
        if document.title == title:
            return [
                {"text": text, "document_id": title, "document_title": title, "page_number": number, "page_label": "Page"}
                for number, text in document.pages
            ]
    raise ValueError(f"The corpus has no document called {title!r}.")


# ---------------------------------------------------------------------------
# Judges
# ---------------------------------------------------------------------------
def lexical_verdicts(answers, material) -> dict[str, list[str | None]]:
    out = {}
    for answer in answers:
        report = v.verify_answer(answer.text, source_chunks(material, answer.source), use_llm=False, max_claims=200)
        out[answer.id] = [c["verdict"] for c in report["claims"] if c["checkable"]]
    return out


@dataclass
class LlmRun:
    verdicts: dict[str, list[str | None]] = field(default_factory=dict)
    #: Per answer and sentence: True when the verdict came from the model
    #: (now or from the cache), False when the deterministic fallback gave it.
    judged: dict[str, list[bool]] = field(default_factory=dict)
    calls: int = 0
    failed_calls: int = 0
    llm_claims: int = 0
    fallback_claims: int = 0
    #: Of ``llm_claims``, how many verdicts came from the cache of earlier runs.
    cached_claims: int = 0
    seconds: float = 0.0
    models: set[str] = field(default_factory=set)


def _claim_key(source: str, text: str) -> str:
    return hashlib.sha1(f"{source}\n{text.strip()}".encode("utf-8"), usedforsecurity=False).hexdigest()[:16]


def load_verdict_cache(path) -> dict[str, dict]:
    if not path:
        return {}
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def save_verdict_cache(path, cache: dict[str, dict]) -> None:
    if not path:
        return
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_suffix(target.suffix + ".tmp")
    temporary.write_text(json.dumps(cache, ensure_ascii=False, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    temporary.replace(target)


def _wait_for_provider(limit: float = 180.0) -> None:
    """Free models trip OpenRouter's circuit breaker now and then; the
    evaluation waits for it to close rather than measuring the fallback."""
    from .openrouter import breaker

    waited = 0.0
    while breaker.is_open() and waited < limit:
        time.sleep(5)
        waited += 5


def llm_verdicts(answers, material, client, *, batch_size: int = 12, pause: float = 4.0,
                 lexical: dict | None = None, cache_path=None) -> LlmRun:
    """The LLM judge over the set, a batch of claims per call; a claim the
    model did not judge gets the deterministic verdict, as in the tutor.

    With ``cache_path`` every model verdict is stored (with the model that
    gave it) and reused on the next run, so a run cut short by a request quota
    resumes where it stopped and the published numbers can be re-derived
    without calling a model again.
    """
    lexical = lexical or lexical_verdicts(answers, material)
    run = LlmRun()
    verdict_cache = load_verdict_cache(cache_path)
    started = time.perf_counter()
    by_source: dict[str, list[LabelledAnswer]] = {}
    for answer in answers:
        by_source.setdefault(answer.source, []).append(answer)
    for source, group in by_source.items():
        pool = v.evidence_pool(source_chunks(material, source))
        claims, owners = [], []
        for answer in group:
            for position, claim in enumerate(c for c in v.split_claims(answer.text) if c.checkable):
                claims.append(v.Claim(index=len(claims), text=claim.text, start=claim.start, end=claim.end,
                                      citations=claim.citations))
                owners.append((answer.id, position))
        judged: dict[int, str] = {}
        for claim in claims:
            entry = verdict_cache.get(_claim_key(source, claim.text))
            if entry and entry.get("verdict"):
                judged[claim.index] = entry["verdict"]
                run.cached_claims += 1
                run.models.add(str(entry.get("model") or "unknown"))
        pending = [claim for claim in claims if claim.index not in judged]
        ranked = v.rank_evidence(claims, pool, v.client_embedder(client)) if pending else {}
        for begin in range(0, len(pending), batch_size):
            batch = pending[begin:begin + batch_size]
            if run.calls:
                time.sleep(pause)
            _wait_for_provider()
            run.calls += 1
            try:
                results = v.llm_judge(client, batch, pool, ranked)
                model = str(client.active_model)
                run.models.add(model)
            except Exception as exc:  # noqa: BLE001 - counted and reported
                run.failed_calls += 1
                logger.warning("LLM judge batch failed: %s", exc)
                continue
            by_index = {claim.index: claim for claim in batch}
            for index, result in results.items():
                judged[index] = result["verdict"]
                if index in by_index:
                    verdict_cache[_claim_key(source, by_index[index].text)] = {
                        "verdict": result["verdict"], "model": model,
                    }
            save_verdict_cache(cache_path, verdict_cache)
        for answer in group:
            run.verdicts[answer.id] = list(lexical[answer.id])
            run.judged[answer.id] = [False] * len(run.verdicts[answer.id])
        for index, (answer_id, position) in enumerate(owners):
            if index in judged:
                run.verdicts[answer_id][position] = judged[index]
                run.judged[answer_id][position] = True
                run.llm_claims += 1
            else:
                run.fallback_claims += 1
    run.seconds = time.perf_counter() - started
    return run


# ---------------------------------------------------------------------------
# Metrics
# ---------------------------------------------------------------------------
def detection_metrics(answers, verdicts: dict[str, list[str | None]],
                      mask: dict[str, list[bool]] | None = None) -> dict:
    """Detection of unbacked sentences; ``mask`` limits it to some sentences."""
    tp = fp = fn = tn = exact = 0
    flagged_by_label = {label: [0, 0] for label in GOLD_WEIGHT}
    confusion: dict[str, dict[str, int]] = {label: {} for label in GOLD_WEIGHT}
    for answer in answers:
        keep = (mask or {}).get(answer.id)
        for position, (gold, predicted) in enumerate(zip(answer.labels, verdicts[answer.id])):
            if mask is not None and not (keep and position < len(keep) and keep[position]):
                continue
            gold_flag, predicted_flag = gold in v.FLAGGED, predicted in v.FLAGGED
            tp += gold_flag and predicted_flag
            fp += (not gold_flag) and predicted_flag
            fn += gold_flag and not predicted_flag
            tn += (not gold_flag) and not predicted_flag
            exact += gold == predicted
            flagged_by_label[gold][0] += predicted_flag
            flagged_by_label[gold][1] += 1
            key = predicted or "none"
            confusion[gold][key] = confusion[gold].get(key, 0) + 1
    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = tp / (tp + fn) if tp + fn else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    total = tp + fp + fn + tn
    return {
        "sentences": total, "tp": tp, "fp": fp, "fn": fn, "tn": tn,
        "precision": round(precision, 3), "recall": round(recall, 3), "f1": round(f1, 3),
        "verdict_accuracy": round(exact / total, 3) if total else 0.0,
        "flag_rate_by_label": {k: round(a / b, 3) if b else None for k, (a, b) in flagged_by_label.items()},
        "confusion": confusion,
    }


def strict_faithfulness(answers, verdicts) -> dict:
    """Gold faithfulness of the answers as written and of what strict mode keeps."""
    before, after, kept_supported, total_supported, removed_flagged, total_flagged = [], [], 0, 0, 0, 0
    emptied = 0
    for answer in answers:
        weights = [GOLD_WEIGHT[label] for label in answer.labels]
        before.append(statistics.mean(weights))
        kept = [GOLD_WEIGHT[label] for label, verdict in zip(answer.labels, verdicts[answer.id]) if verdict not in v.FLAGGED]
        if kept:
            after.append(statistics.mean(kept))
        else:
            emptied += 1
        for label, verdict in zip(answer.labels, verdicts[answer.id]):
            if label == v.SUPPORTED:
                total_supported += 1
                kept_supported += verdict not in v.FLAGGED
            if label in v.FLAGGED:
                total_flagged += 1
                removed_flagged += verdict in v.FLAGGED
    return {
        "faithfulness_without": round(statistics.mean(before), 3),
        "faithfulness_with": round(statistics.mean(after), 3) if after else None,
        "supported_sentences_kept": round(kept_supported / total_supported, 3) if total_supported else None,
        "unbacked_sentences_removed": round(removed_flagged / total_flagged, 3) if total_flagged else None,
        "answers_emptied": emptied,
        "answers": len(answers),
    }


# ---------------------------------------------------------------------------
# Real tutor answers with and without strict mode
# ---------------------------------------------------------------------------
def live_strict_mode(questions, material, client, *, count: int, pause: float = 3.0,
                     progress: Callable[[str], None] | None = None) -> dict:
    """Ask the tutor ``count`` in-scope questions (spread over the corpus),
    check each answer and apply strict mode; faithfulness = grounding score."""
    from .prompts import build_tutor_prompt, build_tutor_system_prompt, new_nonce
    from .rag import NOT_FOUND_MARKER

    in_scope = [q for q in questions if q.is_in_scope]
    step = max(1, len(in_scope) // max(1, count))
    chosen = in_scope[::step][:count]
    rows = []
    for number, question in enumerate(chosen):
        if number:
            time.sleep(pause)
        _wait_for_provider()
        client.last_provider = client.last_model = None
        chunks = source_chunks(material, question.source)
        nonce = new_nonce()
        try:
            answer = client.generate(
                build_tutor_prompt(question.question, chunks, NOT_FOUND_MARKER, nonce=nonce),
                system_instruction=build_tutor_system_prompt("simple", "en", nonce=nonce),
                temperature=0.0, max_output_tokens=1024,
            ).strip()
            model = client.active_model
            if client.use_fallback or NOT_FOUND_MARKER in answer.upper():
                rows.append({"id": question.id, "skipped": "fallback answer" if client.use_fallback else "refused"})
                continue
            time.sleep(pause)
            _wait_for_provider()
            report = v.verify_answer(answer, chunks, client=client, use_llm=True)
            outcome = v.apply_strict_mode(answer, report, chunks=chunks, question=question.question, client=client)
        except Exception as exc:  # noqa: BLE001 - reported per question
            rows.append({"id": question.id, "skipped": f"error: {str(exc)[:120]}"})
            continue
        lexical_before = v.verify_answer(answer, chunks, use_llm=False)["score"]
        lexical_after = v.verify_answer(outcome.text, chunks, use_llm=False)["score"] if outcome.text else None
        rows.append({
            "id": question.id, "model": model, "judge": report["judge"], "judge_model": report["model"],
            "sentences_before": report["checked"], "flagged_before": report["flagged"],
            "score_before": report["score"], "method": outcome.method,
            "sentences_after": outcome.report.get("checked", 0) if outcome.text else 0,
            "score_after": outcome.report.get("score") if outcome.text else None,
            "lexical_before": lexical_before, "lexical_after": lexical_after,
        })
        if progress:
            progress(f"  {question.id}: {report['score']} -> {rows[-1]['score_after']} ({outcome.method})")
    done = [r for r in rows if "skipped" not in r]

    def mean(key):
        values = [r[key] for r in done if r.get(key) is not None]
        return round(statistics.mean(values), 3) if values else None

    return {
        "asked": len(rows), "answered": len(done), "rows": rows,
        "score_before": mean("score_before"), "score_after": mean("score_after"),
        "lexical_before": mean("lexical_before"), "lexical_after": mean("lexical_after"),
        "changed": sum(1 for r in done if r["method"] != "unchanged"),
    }


# ---------------------------------------------------------------------------
# Report
# ---------------------------------------------------------------------------
def _pct(value) -> str:
    return "n/a" if value is None else f"{value * 100:.1f}%"


def render_markdown(result: dict) -> str:
    lines = [
        "# Self-checking tutor: verification evaluation (RQ2)",
        "",
        f"Generated by `{result['command']}` on {result['generated']}.",
        "Every number below comes from that run; rerun the command to reproduce it.",
        "",
        "## Data",
        "",
        f"- Labelled set: `{result['set']}` - {result['answers']} tutor-style answers, "
        f"{result['sentences']} labelled sentences ({', '.join(f'{k} {n}' for k, n in result['label_counts'].items())}); "
        f"{result['bangla_answers']} answers are in Bangla over the English material, "
        f"{result['out_of_scope_answers']} answer questions the material does not cover.",
        f"- Material: `{result['corpus']}` ({result['documents']} documents). Each answer is judged against "
        "the pages of its source document, so retrieval errors do not enter the numbers.",
        "- Positive class: a sentence the material does not back (unsupported or contradicted). "
        "A partly supported sentence is a negative: strict mode keeps it.",
        "",
        "## Detection of unsupported sentences",
        "",
        "| Judge | Precision | Recall | F1 | Verdict accuracy (4 classes) | Flagged: unsupported | Flagged: contradicted | Wrongly flagged: supported | Flagged: partial |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for name, metrics in result["judges"].items():
        rates = metrics["flag_rate_by_label"]
        lines.append(
            f"| {name} | {metrics['precision']:.3f} | {metrics['recall']:.3f} | {metrics['f1']:.3f} | "
            f"{_pct(metrics['verdict_accuracy'])} | {_pct(rates['unsupported'])} | {_pct(rates['contradicted'])} | "
            f"{_pct(rates['supported'])} | {_pct(rates['partial'])} |"
        )
    if result.get("bangla"):
        lines += ["", "Bangla answers only (cross-language):", "",
                  "| Judge | Precision | Recall | F1 |", "|---|---|---|---|"]
        for name, metrics in result["bangla"].items():
            lines.append(f"| {name} | {metrics['precision']:.3f} | {metrics['recall']:.3f} | {metrics['f1']:.3f} |")
    llm = result.get("llm_run")
    if llm:
        lines += ["", f"LLM judge run: {llm['calls']} calls ({llm['failed_calls']} failed), "
                  f"{llm['llm_claims']} sentences judged by the model "
                  f"({llm.get('cached_claims', 0)} of them reused from earlier runs), "
                  f"{llm['fallback_claims']} by the deterministic fallback, {llm['seconds']:.0f} s; "
                  f"served by {', '.join(llm['models']) or 'n/a'}."]
        if llm.get("cache"):
            lines.append(f"The model's verdicts are stored in `{llm['cache']}`; rerunning the command reuses them, "
                         "so these numbers can be re-derived without calling a model.")
        if llm["fallback_claims"]:
            lines.append("Not every sentence was judged by the model (calls failed, e.g. on the free tier's daily "
                         "request cap), so the model's accuracy is reported only on the sentences it judged, next to "
                         "the deterministic judge on the same sentences; the mixed row is what a student sees.")
    else:
        lines += ["", f"LLM judge: not run ({result.get('llm_skipped', 'no model configured')})."]
    lines += ["", "Confusion (gold label -> verdict):", ""]
    for name, metrics in result["judges"].items():
        cells = "; ".join(
            f"{gold}: " + ", ".join(f"{k} {n}" for k, n in sorted(row.items())) for gold, row in metrics["confusion"].items()
        )
        lines.append(f"- {name}: {cells}")
    lines += [
        "",
        "## Faithfulness with and without strict mode",
        "",
        "Labelled set (gold labels of the sentences that remain; strict mode without a model drops flagged sentences):",
        "",
        "| Judge used by strict mode | Faithfulness without | Faithfulness with | Supported sentences kept | Unbacked sentences removed | Answers emptied |",
        "|---|---|---|---|---|---|",
    ]
    for name, row in result["strict"].items():
        lines.append(
            f"| {name} | {_pct(row['faithfulness_without'])} | {_pct(row['faithfulness_with'])} | "
            f"{_pct(row['supported_sentences_kept'])} | {_pct(row['unbacked_sentences_removed'])} | "
            f"{row['answers_emptied']} of {row['answers']} |"
        )
    live = result.get("live")
    lines += ["", "Real tutor answers (the model answers in-scope questions; grounding score by the LLM judge, "
              "deterministic score in brackets):", ""]
    if live and live.get("answered"):
        lines += [
            f"- {live['answered']} of {live['asked']} questions answered, strict mode changed {live['changed']}.",
            f"- Mean grounding without strict mode: {_pct(live['score_before'])} ({_pct(live['lexical_before'])}); "
            f"with strict mode: {_pct(live['score_after'])} ({_pct(live['lexical_after'])}).",
            "",
            "| Question | Model | Sentences | Flagged | Score | Strict mode | Sentences after | Score after |",
            "|---|---|---|---|---|---|---|---|",
        ]
        for row in live["rows"]:
            if "skipped" in row:
                lines.append(f"| {row['id']} | - | - | - | - | skipped: {row['skipped']} | - | - |")
            else:
                lines.append(
                    f"| {row['id']} | {row['model']} | {row['sentences_before']} | {row['flagged_before']} | "
                    f"{_pct(row['score_before'])} | {row['method']} | {row['sentences_after']} | {_pct(row['score_after'])} |"
                )
    else:
        lines.append(f"- Not run ({(live or {}).get('note', 'use --live-answers N with a model configured')}).")
    lines += [
        "",
        "## Limitations",
        "",
        "- The labelled set was written by the project team, so the planted errors follow our idea of a tutor's "
        "mistakes; contradictions that reuse the material's own words (swapped terms, wrong word-numbers) are the "
        "hardest case for the deterministic judge by design.",
        "- The LLM judge is a free OpenRouter model routed by availability; its numbers vary between runs and models.",
        "- Live faithfulness is scored by the same kind of judge that strict mode uses, which favours strict mode; "
        "the deterministic score is shown next to it as a second opinion.",
        "",
    ]
    return "\n".join(lines)
