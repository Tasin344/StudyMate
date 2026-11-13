"""Check that the evaluation question set still fits the sample corpus.

The evaluation is only meaningful when the material really contains the
passage that answers every in-scope question, and when the key points of a
question are really in that passage.  This script checks both, so a change
to the corpus or to the question set is caught before a long run.

Usage::

    python scripts/check_evaluation_set.py
    python scripts/check_evaluation_set.py --corpus evaluation/corpus \\
        --questions evaluation/question_set.json
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "studymate.settings")
os.environ.setdefault("DJANGO_DEBUG", "1")

import django  # noqa: E402

django.setup()

from apps.ai_engine.evaluation import (  # noqa: E402
    _reference_is_in_material,
    key_point_coverage,
    load_corpus,
    load_questions,
)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--corpus",
        default=str(ROOT / "evaluation" / "corpus"),
        help="The directory with the sample material.",
    )
    parser.add_argument(
        "--verification-set",
        default=str(ROOT / "evaluation" / "verification_set.json"),
        help="The labelled tutor answers of the verification evaluation (RQ2).",
    )
    parser.add_argument(
        "--questions",
        default=str(ROOT / "evaluation" / "question_set.json"),
        help="The question set to check.",
    )
    arguments = parser.parse_args()

    material = load_corpus(arguments.corpus)
    questions = load_questions(arguments.questions)

    problems = 0
    in_scope = 0
    for question in questions:
        if not question.is_in_scope:
            continue
        in_scope += 1
        if not _reference_is_in_material(question, material):
            problems += 1
            print(
                f"[FAIL] {question.id}: the reference passage is not in the material."
            )
            continue
        coverage = key_point_coverage(question.reference, question.key_points)
        if coverage < 1.0:
            problems += 1
            missing = [
                point
                for point in question.key_points
                if key_point_coverage(question.reference, [point]) < 1.0
            ]
            print(
                f"[FAIL] {question.id}: the reference passage does not cover "
                f"{missing}."
            )

    # The verification set: every answer belongs to a known question and a
    # corpus document, and the verifier splits it into exactly the labelled
    # sentences (otherwise the labels would be compared with other sentences).
    from apps.ai_engine.verification_eval import alignment_problems, load_verification_set

    answers = load_verification_set(arguments.verification_set)
    known = {question.id for question in questions}
    for answer in answers:
        if answer.question_id not in known:
            problems += 1
            print(f"[FAIL] {answer.id}: unknown question {answer.question_id}.")
        if answer.source not in material.titles:
            problems += 1
            print(f"[FAIL] {answer.id}: unknown source document {answer.source!r}.")
    for problem in alignment_problems(answers):
        problems += 1
        print(f"[FAIL] {problem}")

    out_of_scope = sum(1 for question in questions if not question.is_in_scope)
    print()
    print(f"Documents  : {len(material.documents)} ({material.page_count} pages)")
    print(f"Questions  : {len(questions)} ({in_scope} in scope, {out_of_scope} out of scope)")
    print(f"Verification: {len(answers)} labelled answers, {sum(len(a.labels) for a in answers)} sentences")
    if problems:
        print(f"[FAIL] {problems} problem(s) found.")
        return 1
    print("[PASS] every in-scope question is answered by the material.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
