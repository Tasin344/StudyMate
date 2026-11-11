"""Rebuild the ChromaDB collection from the chunks stored in the database.

Usage::

    python manage.py reindex_vectors            # re-embed every ready document
    python manage.py reindex_vectors --drop     # start from an empty collection
    python manage.py reindex_vectors --document <uuid>

The chunks, their text and their page numbers all live in MySQL, so the
vector store can always be rebuilt from them.  That matters because the
on-disk index can end up in a state where the vectors are stored but are no
longer findable - the tutor then reports "not found in your material" for
material the student really did upload.  ``--drop`` throws the damaged
collection away and builds a fresh one, which is the only way to recover
from that state; without it the existing vectors are overwritten in place,
which is enough after an ordinary re-index.
"""

from __future__ import annotations

from django.core.management.base import BaseCommand, CommandError

from apps.ai_engine.gemini_client import GeminiClient
from apps.ai_engine.vector_store import VectorStore, build_metadata
from apps.core.utils import stable_id
from apps.documents.models import Chunk, Document

#: Page label per file type, matching the indexer.
PAGE_LABELS = {
    "pdf": "Page",
    "docx": "Page",
    "pptx": "Slide",
    "txt": "Section",
}


class Command(BaseCommand):
    help = "Rebuild the ChromaDB collection from the chunks in the database."

    def add_arguments(self, parser):
        parser.add_argument(
            "--drop",
            action="store_true",
            help="Delete the collection first and build a fresh one.",
        )
        parser.add_argument(
            "--document",
            help="Only re-index this document id.",
        )

    def handle(self, *args, **options):
        from django.conf import settings

        store = VectorStore()
        client = GeminiClient()

        if options["drop"]:
            self._drop_collection(store)

        # Every document that has chunks is re-indexed, not only the ones
        # whose status is ``ready``.  A document whose embedding step failed
        # still has its chunks in the database, and those chunks are exactly
        # what is missing from the collection, so leaving them out would
        # keep the tutor from finding that material.
        documents = Document.objects.filter(id__in=Chunk.objects.values("document_id"))
        if options["document"]:
            documents = documents.filter(pk=options["document"])
            if not documents.exists():
                raise CommandError(
                    f"No document with chunks and id '{options['document']}'."
                )

        total_vectors = 0
        total_documents = 0
        failures = []
        for document in documents:
            try:
                written = self._index_document(document, client, store)
            except Exception as exc:  # noqa: BLE001
                self.stderr.write(
                    self.style.ERROR(f"  {document.title}: failed ({exc})")
                )
                failures.append((document, exc))
                continue
            total_vectors += written
            total_documents += 1
            if written:
                # The document is indexed again, so it is embedded again.
                Document.objects.filter(pk=document.pk).update(embedded=True)
            self.stdout.write(
                f"  {document.title}: {written} vectors "
                f"({document.chunk_count} chunks)"
            )

        self.stdout.write(
            self.style.SUCCESS(
                f"Re-indexed {total_documents} documents, {total_vectors} vectors "
                f"into '{store.collection_name}' at {settings.CHROMA_DIR}."
            )
        )
        if failures:
            self.stderr.write(
                self.style.WARNING(
                    f"{len(failures)} document(s) failed to re-index."
                )
            )

        # A dropped collection leaves its files behind, so a rebuild sweeps
        # them up; otherwise the directory would grow with every rebuild.
        removed = store.prune_orphaned_segments()
        if removed:
            self.stdout.write(f"Removed {removed} orphaned vector director(ies).")

    # -- helpers --------------------------------------------------------
    def _drop_collection(self, store: VectorStore) -> None:
        """Delete the collection so that it is built again from scratch."""
        if store.drop_collection():
            self.stdout.write(f"Dropped collection '{store.collection_name}'.")
        else:
            self.stdout.write(
                self.style.WARNING(
                    "Could not drop the collection; it will be rebuilt in place."
                )
            )

    def _index_document(self, document, client: GeminiClient, store: VectorStore) -> int:
        """Re-embed one document's chunks and write them to the store."""
        chunks = list(
            Chunk.objects.filter(document=document).order_by("index").values(
                "index",
                "text",
                "page_number",
                "char_start",
            )
        )
        if not chunks:
            return 0

        page_label = PAGE_LABELS.get(document.file_type, "Page")
        texts = [chunk["text"] for chunk in chunks]
        vectors = client.embed_documents(texts)

        if len(vectors) != len(chunks):
            raise CommandError(
                f"Expected {len(chunks)} embeddings for '{document.title}' "
                f"but received {len(vectors)}."
            )

        ids = [
            stable_id(
                document.id, chunk["index"], chunk["page_number"], chunk["char_start"]
            )
            for chunk in chunks
        ]
        metadatas = [
            build_metadata(
                user_id=str(document.owner_id),
                course_id=str(document.course_id),
                document_id=str(document.id),
                document_title=document.title,
                page_number=chunk["page_number"],
                page_label=page_label,
                chunk_index=chunk["index"],
                file_type=document.file_type,
            )
            for chunk in chunks
        ]

        written = 0
        batch_size = 200
        for start in range(0, len(ids), batch_size):
            stop = start + batch_size
            written += store.upsert(
                ids=ids[start:stop],
                embeddings=vectors[start:stop],
                documents=texts[start:stop],
                metadatas=metadatas[start:stop],
            )
        return written
