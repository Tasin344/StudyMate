"""Run the experimental evaluation of the RAG pipeline.

The proposal asks for a comparison of the grounded pipeline with a plain LLM
baseline over a fixed question set, together with the effect of the chunk
size, the number of retrieved passages and the refusal threshold.  This
command runs that experiment and writes the numbers down.

Usage::

    # The sample material that ships with the project
    python manage.py run_evaluation

    # The material of a course a student uploaded
    python manage.py run_evaluation --course <course-id>

    # Every sweep, with the answers generated at every point
    python manage.py run_evaluation --full

The evaluation never touches a student's own collection: the material is
re-indexed into a scratch vector store of its own, so a run can be repeated
and a sweep can change the chunk size without rewriting anybody's index.
"""

from __future__ import annotations

import json
import shutil
from datetime import datetime
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from apps.ai_engine.evaluation import (
    EVALUATION_COURSE_ID,
    EVALUATION_USER_ID,
    QuizQuality,
    build_index,
    build_report,
    check_quiz_questions,
    compute_metrics,
    evaluate_retrieval,
    load_corpus,
    load_course_material,
    load_questions,
    render_markdown,
    run_baseline,
    sweep_thresholds,
    TunableRAGService,
)
from apps.ai_engine.gemini_client import GeminiClient
from apps.ai_engine.generation import GenerationService
from apps.ai_engine.vector_store import VectorStore

#: Where the scratch vector store of the evaluation lives.
SCRATCH_DIR_NAME = ".chroma_evaluation"

#: The thresholds the refusal behaviour is swept over.
DEFAULT_THRESHOLDS = (0.0, 0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9)

#: The chunk sizes the retrieval is swept over.
DEFAULT_CHUNK_SIZES = (300, 600, 900, 1200)

#: The numbers of retrieved passages the retrieval is swept over.
DEFAULT_TOP_KS = (1, 3, 6, 10)


class Command(BaseCommand):
    help = "Evaluate the RAG pipeline against a plain LLM baseline."

    def add_arguments(self, parser):
        parser.add_argument(
            "--corpus",
            default=str(settings.BASE_DIR / "evaluation" / "corpus"),
            help="The directory with the sample material.",
        )
        parser.add_argument(
            "--questions",
            default=str(settings.BASE_DIR / "evaluation" / "question_set.json"),
            help="The question set to run.",
        )
        parser.add_argument(
            "--course",
            help="Evaluate the material of this course instead of the sample corpus.",
        )
        parser.add_argument(
            "--output",
            default=str(settings.BASE_DIR / "reports"),
            help="The directory the report is written to.",
        )
        parser.add_argument(
            "--chunk-sizes",
            default=",".join(str(size) for size in DEFAULT_CHUNK_SIZES),
            help="The chunk sizes of the sweep.",
        )
        parser.add_argument(
            "--top-ks",
            default=",".join(str(value) for value in DEFAULT_TOP_KS),
            help="The numbers of retrieved passages of the sweep.",
        )
        parser.add_argument(
            "--thresholds",
            default=",".join(str(value) for value in DEFAULT_THRESHOLDS),
            help="The refusal thresholds of the sweep.",
        )
        parser.add_argument(
            "--judge",
            choices=["auto", "model", "lexical"],
            default="auto",
            help="How the generated quiz questions are checked.",
        )
        parser.add_argument(
            "--quiz-questions",
            type=int,
            default=50,
            help="How many generated quiz questions are sampled.",
        )
        parser.add_argument(
            "--no-baseline",
            action="store_true",
            help="Skip the plain LLM baseline.",
        )
        parser.add_argument(
            "--no-sweep",
            action="store_true",
            help="Skip the sweeps over the chunk size and the number of passages.",
        )
        parser.add_argument(
            "--full",
            action="store_true",
            help=(
                "Answer the questions at every point of the sweeps instead of "
                "measuring the retrieval alone. Much slower."
            ),
        )
        parser.add_argument(
            "--keep-store",
            action="store_true",
            help="Keep the scratch vector store after the run.",
        )

    def handle(self, *args, **options):
        client = GeminiClient()
        questions = load_questions(options["questions"])
        if not questions:
            raise CommandError(f"No questions in {options['questions']}.")

        material = self._load_material(options)
        if not material.documents:
            raise CommandError("There is no material to evaluate.")

        provider = {
            "mode": "local fallback" if client.use_fallback else "gemini",
            "text_model": client.text_model if not client.use_fallback else "extractive fallback",
            "embed_model": client.embed_model if not client.use_fallback else "hashed bag of words",
            "fallback": client.use_fallback,
        }
        self.stdout.write(f"Provider: {provider['mode']} ({provider['text_model']})")

        scratch = Path(settings.BASE_DIR) / SCRATCH_DIR_NAME
        self._reset_scratch(scratch)
        store = VectorStore(path=str(scratch), collection_name="evaluation")

        try:
            report = self._run(
                client=client,
                store=store,
                material=material,
                questions=questions,
                options=options,
                provider=provider,
            )
        finally:
            if not options["keep_store"]:
                # ChromaDB keeps the database file open for as long as the
                # client lives, and on Windows an open file cannot be
                # deleted - so the client is closed first, otherwise the
                # scratch store of every run would pile up on disk.
                VectorStore.reset()
                shutil.rmtree(scratch, ignore_errors=True)

        self._write(report, Path(options["output"]))
        self._summarise(report)

    # -- the experiment --------------------------------------------------
    def _run(
        self,
        *,
        client,
        store,
        material,
        questions,
        options,
        provider,
    ) -> dict:
        chunk_size = settings.RAG_CHUNK_SIZE
        top_k = settings.RAG_TOP_K
        threshold = (
            settings.RAG_FALLBACK_SIMILARITY_THRESHOLD
            if client.use_fallback
            else settings.RAG_SIMILARITY_THRESHOLD
        )

        self.stdout.write("Indexing the material...")
        written = build_index(
            material,
            client=client,
            store=store,
            chunk_size=chunk_size,
            overlap=settings.RAG_CHUNK_OVERLAP,
        )
        self.stdout.write(f"  {written} vectors written.")

        rag = TunableRAGService(
            client=client,
            store=store,
            threshold=threshold,
        )

        # --- the main run -----------------------------------------------
        self.stdout.write(f"Answering {len(questions)} questions...")
        from apps.ai_engine.evaluation import EvaluationRunner

        runner = EvaluationRunner(
            rag=rag,
            questions=questions,
            material=material,
            top_k=top_k,
        )
        records = runner.run()
        rag_metrics = compute_metrics(records)
        self.stdout.write(
            f"  accuracy {rag_metrics.accuracy:.0%}, "
            f"refusal accuracy {rag_metrics.refusal_accuracy:.0%}, "
            f"hit rate {rag_metrics.retrieval_hit_rate:.0%}."
        )

        # --- the plain LLM baseline -------------------------------------
        baseline_records = None
        baseline_metrics = None
        baseline_note = ""
        if options["no_baseline"]:
            baseline_note = "the baseline was switched off"
        elif client.use_fallback:
            baseline_note = (
                "the local fallback provider quotes the retrieved passages and cannot "
                "answer without them, so a closed-book baseline is not possible"
            )
        else:
            self.stdout.write("Answering the same questions without the material...")
            baseline_records = run_baseline(client, questions, material)
            baseline_metrics = compute_metrics(baseline_records)
            self.stdout.write(
                f"  accuracy {baseline_metrics.accuracy:.0%}, "
                f"refusal accuracy {baseline_metrics.refusal_accuracy:.0%}."
            )

        # --- the threshold sweep ----------------------------------------
        thresholds = _numbers(options["thresholds"])
        rows = sweep_thresholds(records, thresholds)

        # --- the parameter sweeps ---------------------------------------
        sweep: dict = {}
        if not options["no_sweep"]:
            sweep = self._sweep(
                client=client,
                store=store,
                material=material,
                questions=questions,
                top_k=top_k,
                threshold=threshold,
                options=options,
            )

        # --- the quality of the generated questions ----------------------
        quiz_quality = self._quiz_quality(
            client=client,
            rag=rag,
            material=material,
            options=options,
        )

        return build_report(
            material=material,
            questions=questions,
            configuration={
                "chunk_size": chunk_size,
                "chunk_overlap": settings.RAG_CHUNK_OVERLAP,
                "top_k": top_k,
                "refusal_threshold": threshold,
                "correctness_threshold": "60% of the key points",
                "judge": options["judge"],
                "sweep_mode": (
                    "the answers were generated at every point of the sweep"
                    if options["full"]
                    else "only the retrieval was measured at every point of the sweep"
                ),
            },
            rag_metrics=rag_metrics,
            rag_records=records,
            baseline_metrics=baseline_metrics,
            baseline_records=baseline_records,
            baseline_note=baseline_note,
            threshold_rows=rows,
            sweep=sweep,
            quiz_quality=quiz_quality,
            provider=provider,
        )

    def _sweep(
        self,
        *,
        client,
        store,
        material,
        questions,
        top_k,
        threshold,
        options,
    ) -> dict:
        """Sweep the chunk size and the number of retrieved passages.

        By default only the retrieval is measured, so the sweep costs one
        embedding per question instead of one answer per question.  The
        numbers it produces are the retrieval hit rate and the similarity the
        refusal threshold is applied to.

        With ``--full`` the questions are answered at every point of the
        sweep, so the correctness is measured as well.  That is a lot more
        work - one answer per question per point of the sweep - which is
        exactly why it is not the default.
        """
        sweep: dict = {}
        full = bool(options["full"])
        in_scope = sum(1 for question in questions if question.is_in_scope)

        chunk_sizes = _numbers(options["chunk_sizes"])
        rows = []
        for size in chunk_sizes:
            self.stdout.write(f"  sweeping the chunk size {size}...")
            store.drop_collection()
            build_index(
                material,
                client=client,
                store=store,
                chunk_size=int(size),
                overlap=settings.RAG_CHUNK_OVERLAP,
            )
            rag = TunableRAGService(client=client, store=store, threshold=threshold)
            summary = self._measure(
                rag=rag,
                questions=questions,
                material=material,
                top_k=top_k,
                in_scope=in_scope,
                full=full,
            )
            summary["chunk_size"] = int(size)
            rows.append(summary)
        sweep["chunk_size"] = rows

        # The top-k sweep uses the default chunk size again.
        store.drop_collection()
        build_index(
            material,
            client=client,
            store=store,
            chunk_size=settings.RAG_CHUNK_SIZE,
            overlap=settings.RAG_CHUNK_OVERLAP,
        )
        rag = TunableRAGService(client=client, store=store, threshold=threshold)
        rows = []
        for value in _numbers(options["top_ks"]):
            self.stdout.write(f"  sweeping the top-k {value}...")
            summary = self._measure(
                rag=rag,
                questions=questions,
                material=material,
                top_k=int(value),
                in_scope=in_scope,
                full=full,
            )
            summary["top_k"] = int(value)
            rows.append(summary)
        sweep["top_k"] = rows

        return sweep

    @staticmethod
    def _measure(
        *,
        rag,
        questions,
        material,
        top_k,
        in_scope,
        full,
    ) -> dict:
        """Measure one point of a sweep."""
        if not full:
            return evaluate_retrieval(rag=rag, questions=questions, top_k=top_k)

        from apps.ai_engine.evaluation import EvaluationRunner, summarise_run

        runner = EvaluationRunner(
            rag=rag,
            questions=questions,
            material=material,
            top_k=top_k,
        )
        return summarise_run(runner.run(), in_scope)

    def _quiz_quality(self, *, client, rag, material, options) -> QuizQuality | None:
        """Generate a quiz and measure the error rate of its questions."""
        judge = options["judge"]
        if judge == "auto":
            judge = "model" if not client.use_fallback else "lexical"

        wanted = int(options["quiz_questions"])
        self.stdout.write(f"Generating a quiz to sample {wanted} questions from...")
        try:
            generation = GenerationService(client=client, rag=rag)
            output = generation.generate_quiz(
                user_id=EVALUATION_USER_ID,
                course_id=EVALUATION_COURSE_ID,
                count=max(wanted, 20),
            )
        except Exception as exc:  # noqa: BLE001 - a failure is a result, not a crash
            self.stdout.write(self.style.WARNING(f"  The quiz could not be generated: {exc}"))
            return None

        questions = list(output.questions)[:wanted]
        report = check_quiz_questions(
            questions,
            material,
            judge=judge,
            client=client if judge == "model" else None,
        )
        self.stdout.write(
            f"  {report.sampled} questions sampled, error rate {report.error_rate:.0%} "
            f"({report.judge} judge)."
        )
        return report

    # -- the material ----------------------------------------------------
    def _load_material(self, options):
        if options["course"]:
            from apps.courses.models import Course

            try:
                course = Course.objects.get(pk=options["course"])
            except (Course.DoesNotExist, ValueError) as exc:
                raise CommandError(f"No course with the id {options['course']!r}.") from exc
            return load_course_material(course)
        return load_corpus(options["corpus"])

    @staticmethod
    def _reset_scratch(scratch: Path) -> None:
        """Empty the scratch store so that every run starts the same way."""
        shutil.rmtree(scratch, ignore_errors=True)
        scratch.mkdir(parents=True, exist_ok=True)

    # -- the report ------------------------------------------------------
    def _write(self, report: dict, directory: Path) -> None:
        directory.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d-%H%M")
        json_path = directory / f"evaluation-{stamp}.json"
        markdown_path = directory / f"evaluation-{stamp}.md"
        json_path.write_text(
            json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8"
        )
        markdown_path.write_text(render_markdown(report), encoding="utf-8")
        self.stdout.write(f"Report written to {markdown_path}")

    def _summarise(self, report: dict) -> None:
        rag = report.get("rag", {})
        baseline = report.get("baseline", {})
        self.stdout.write("")
        self.stdout.write(self.style.SUCCESS("Evaluation finished."))
        self.stdout.write(
            f"  answer correctness : {rag.get('accuracy', 0):.0%}"
        )
        self.stdout.write(
            f"  retrieval hit rate : {rag.get('retrieval_hit_rate', 0):.0%}"
        )
        self.stdout.write(
            f"  refusal accuracy   : {rag.get('refusal_accuracy', 0):.0%}"
        )
        if baseline.get("available") is False:
            self.stdout.write(f"  baseline           : not run ({baseline.get('reason', '')})")
        else:
            self.stdout.write(
                f"  baseline accuracy  : {baseline.get('accuracy', 0):.0%}"
            )


def _numbers(value: str) -> list[float]:
    """Read a comma separated list of numbers."""
    numbers: list[float] = []
    for part in str(value).split(","):
        part = part.strip()
        if not part:
            continue
        try:
            numbers.append(float(part))
        except ValueError as exc:
            raise CommandError(f"{part!r} is not a number.") from exc
    return numbers
