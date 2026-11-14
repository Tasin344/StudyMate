"""Score the deterministic concept extractor on the labelled check.

    manage.py check_concept_extraction [--report docs/evaluation/concept-extraction.md]

Builds the two labelled courses of ``apps/learner/showcase/gold.py`` (the
BIO 101 showcase material read through the real PDF/TXT extractors, and a
CSE 111 style proposal with its junk uploads) inside a transaction that is
rolled back, with the language model switched off, and prints concept and
prerequisite precision/recall.  Nothing is written to the database.
"""

from __future__ import annotations

from pathlib import Path

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand
from django.db import transaction
from django.test.utils import override_settings
from django.utils import timezone

from apps.courses.models import Course
from apps.documents.models import Chunk, Document, DocumentPage
from apps.documents.services import chunk_document
from apps.learner.extraction import build_concept_map
from apps.learner.models import Concept, ConceptEdge
from apps.learner.showcase import MATERIALS, extracted_pages, gold


def _document(course, title, pages, file_type, key_terms=()):
    document = Document.objects.create(
        owner=course.owner, course=course, title=title, original_filename=f"{title}.{file_type}",
        file_type=file_type, status=Document.Status.READY, page_count=len(pages), key_terms=list(key_terms),
    )
    DocumentPage.objects.bulk_create([
        DocumentPage(document=document, page_number=n, text=t, char_count=len(t)) for n, t in pages])
    Chunk.objects.bulk_create([
        Chunk(document=document, owner=course.owner, course=course, index=c.index, text=c.text,
              page_number=c.page_number, char_start=c.char_start, char_end=c.char_end)
        for c in chunk_document(pages)])


def _map(course):
    concepts = [(c.key, list(c.aliases or [])) for c in Concept.objects.filter(course=course)]
    edges = [(e.prerequisite.key, e.dependent.key)
             for e in ConceptEdge.objects.filter(course=course).select_related("prerequisite", "dependent")]
    return concepts, edges


class _Rollback(Exception):
    pass


class Command(BaseCommand):
    help = "Precision/recall of the heuristic concept extractor on the labelled showcase and proposal courses."

    def add_arguments(self, parser):
        parser.add_argument("--report", help="Also write the results as Markdown to this path.")

    def handle(self, *args, **options):
        results = {}
        try:
            with transaction.atomic(), override_settings(LEARNER_LLM_EXTRACTION=False):
                stamp = f"{timezone.now():%H%M%S%f}"
                user = get_user_model().objects.create_user(f"extraction-check-{stamp}", f"extraction-check-{stamp}@example.invalid")
                bio = Course.objects.create(owner=user, code="BIO 101", title="Photosynthesis")
                for material in MATERIALS:
                    _document(bio, material.title, extracted_pages(material), material.file_type)
                build_concept_map(bio)
                concepts, edges = _map(bio)
                results["BIO 101 showcase (5 documents)"] = (gold.score(
                    concepts, edges, required=gold.BIO_REQUIRED, acceptable=gold.BIO_ACCEPTABLE,
                    required_edges=gold.BIO_REQUIRED_EDGES, acceptable_edges=gold.BIO_ACCEPTABLE_EDGES), True)
                cse = Course.objects.create(owner=user, code="CSE 111", title="SDP")
                _document(cse, "SDP Proposal", gold.CSE_PAGES, "pdf")
                for title, text, key_terms in gold.CSE_EXTRA_DOCUMENTS:
                    _document(cse, title, [(1, text)], "txt", key_terms)
                build_concept_map(cse)
                concepts, edges = _map(cse)
                # Edges are not labelled for the proposal: only junk endpoints are checked.
                results["CSE 111 style proposal (+2 junk uploads)"] = (gold.score(
                    concepts, edges, required=gold.CSE_REQUIRED, acceptable=gold.CSE_ACCEPTABLE,
                    junk=gold.CSE_JUNK), False)
                raise _Rollback
        except _Rollback:
            pass

        lines = [
            "| Course | Concepts | Concept precision | Concept recall | Junk concepts | Edges | "
            "Edge precision | Edge recall |",
            "|---|---|---|---|---|---|---|---|",
        ]
        for name, (s, labelled) in results.items():
            edge_p = f"{s.edge_precision:.2f}" if labelled and s.edges else "-"
            edge_r = f"{s.edge_recall:.2f}" if labelled else "-"
            lines.append(f"| {name} | {s.concepts} | {s.concept_precision:.2f} | {s.concept_recall:.2f} | "
                         f"{len(s.junk)} | {s.edges} | {edge_p} | {edge_r} |")
        details = []
        for name, (s, labelled) in results.items():
            line = f"- {name}: not acceptable {s.wrong or 'none'}; missing {s.missing or 'none'}"
            if labelled:
                line += f"; unexpected edges {s.wrong_edges or 'none'}; missing edges {s.missing_edges or 'none'}"
            details.append(line + ".")
        table = "\n".join(lines)
        self.stdout.write(table)
        self.stdout.write("\n".join(details))
        if options.get("report"):
            path = Path(options["report"])
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(
                "# Concept extraction without a language model (labelled check)\n\n"
                "Generated by `manage.py check_concept_extraction --report docs/evaluation/concept-extraction.md` "
                f"on {timezone.localdate():%Y-%m-%d}. Gold sets: `apps/learner/showcase/gold.py` (hand-labelled; "
                "a concept counts as correct when its name or an alias is in the acceptable set, an edge when "
                "the (prerequisite, dependent) pair is). The model is switched off: these are the numbers of "
                "the deterministic fallback that runs when the free model is unavailable.\n\n"
                f"{table}\n\n" + "\n".join(details) + "\n",
                encoding="utf-8",
            )
            self.stdout.write(self.style.SUCCESS(f"Wrote {path}"))
