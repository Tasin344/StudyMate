"""Report the health of the ChromaDB vector store.

Usage::

    python manage.py vector_status
    python manage.py vector_status --sample 200

The interesting number is not how many vectors are *stored* but how many are
*findable*.  A collection can hold every vector and still answer "not found
in your material", because the vectors that are missing from the search index
are still in the metadata store.  This command samples vectors, asks the
index for each one by its own embedding, and reports how many come back.

Two things are reported:

* the vectors of the chunks that are in the database - the material the tutor
  is supposed to be able to find.  These are checked one by one, because they
  are the ones that matter and because a plain sample of the collection is
  blind to them: they are usually at the newest end, and the newest end is
  exactly where a drifted index is missing its vectors.
* a sample of the whole collection, oldest and newest, which says whether the
  index as a whole is in step.

A short count means the index is damaged; the repair is to rebuild it from
the database with ``manage.py reindex_vectors --drop``.
"""

from __future__ import annotations

from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = "Report how many of the stored vectors are actually findable."

    def add_arguments(self, parser):
        parser.add_argument(
            "--sample",
            type=int,
            default=50,
            help="How many vectors of the whole collection to check (default: 50).",
        )
        parser.add_argument(
            "--repair",
            action="store_true",
            help="Re-tag vectors whose owner/course disagrees with their document.",
        )

    def handle(self, *args, **options):
        from django.conf import settings

        from apps.ai_engine.vector_store import VectorStore

        store = VectorStore()
        collection = store.collection

        total = store.count()
        self.stdout.write(f"Collection : {store.collection_name}")
        self.stdout.write(f"Directory  : {settings.CHROMA_DIR}")
        self.stdout.write(f"Stored     : {total} vectors")

        others = self._other_collections(store)
        for name, count in others:
            self.stdout.write(f"Also found : '{name}' with {count} vectors")

        if not total:
            self.stdout.write(self.style.WARNING("The collection is empty."))
            self._report_against_the_database(collection, total)
            return

        sample_size = max(1, min(int(options["sample"]), total))
        found, checked, missing = self._check_findable(collection, sample_size, total)

        self.stdout.write(f"Checked    : {checked} sampled vectors")
        self.stdout.write(f"Findable   : {found}/{checked}")

        if missing:
            self.stdout.write(
                self.style.ERROR(
                    f"{missing} sampled vectors are stored but NOT findable. "
                    f"The search index is damaged; rebuild it with "
                    f"'manage.py reindex_vectors --drop'."
                )
            )

        # Always run: when the sample shows damage, which material the tutor
        # cannot reach is exactly what the admin needs to know.
        database_ok = self._report_against_the_database(collection, total)
        healthy = not missing and database_ok
        healthy = self._check_tags(store, repair=options["repair"]) and healthy
        if healthy:
            self.stdout.write(self.style.SUCCESS("The index looks healthy."))

    def _check_tags(self, store, *, repair: bool) -> bool:
        """Vectors whose owner/course tags disagree with their document.

        The tutor's search is filtered by these tags, so such vectors are
        invisible to the document's owner (every question about that
        material is answered "not found") although they are stored and
        findable. ``--repair`` re-tags them in place.
        """
        from apps.documents.models import Document

        documents = {
            str(pk): (str(owner), str(course), title)
            for pk, owner, course, title in Document.objects.values_list("id", "owner_id", "course_id", "title")
        }
        metadatas = store.collection.get(include=["metadatas"]).get("metadatas") or []
        wrong: dict[str, int] = {}
        for metadata in metadatas:
            expected = documents.get(str(metadata.get("document_id")))
            if expected and (metadata.get("user_id"), metadata.get("course_id")) != expected[:2]:
                wrong[str(metadata["document_id"])] = wrong.get(str(metadata["document_id"]), 0) + 1
        if not wrong:
            self.stdout.write("Owner tags : every vector matches its document's owner and course")
            return True
        count = sum(wrong.values())
        if not repair:
            self.stdout.write(self.style.ERROR(
                f"{count} vectors are mis-tagged: their owner/course differs from their document, so the "
                f"owner's searches never see them. Fix with 'manage.py vector_status --repair'."
            ))
            for document_id in sorted(wrong, key=lambda d: documents[d][2]):
                self.stdout.write(f"  mis-tagged: {documents[document_id][2]} ({wrong[document_id]} vectors)")
            return False
        fixed = sum(
            store.retag_document(document_id, user_id=documents[document_id][0], course_id=documents[document_id][1])
            for document_id in wrong
        )
        self.stdout.write(self.style.SUCCESS(f"Re-tagged {fixed} vectors of {len(wrong)} documents."))
        return True

    def _report_against_the_database(self, collection, total: int) -> None:
        """Check the vectors of the chunks that are in the database.

        These are the vectors the tutor is supposed to be able to find, so
        they are checked one by one rather than sampled.  A vector is
        *missing* when the collection does not hold it at all and *lost* when
        it is there but the search index cannot reach it - the second case is
        the one that makes the tutor answer "not found in your material".
        """
        from apps.core.utils import stable_id
        from apps.documents.models import Chunk, Document

        titles = dict(
            Document.objects.values_list("id", "title")
        )
        chunks = list(
            Chunk.objects.values(
                "id",
                "document_id",
                "index",
                "page_number",
                "char_start",
            )
        )
        if not chunks:
            self.stdout.write("Expected   : 0 vectors (no chunks in the database)")
            return True

        wanted = {
            stable_id(c["document_id"], c["index"], c["page_number"], c["char_start"]): c
            for c in chunks
        }
        stored = set(collection.get(include=[]).get("ids") or [])
        missing = [i for i in wanted if i not in stored]
        present = [i for i in wanted if i in stored]

        self.stdout.write(
            f"Expected   : {len(wanted)} vectors (chunks in the database)"
        )
        if missing:
            self.stdout.write(
                self.style.ERROR(
                    f"{len(missing)} of them are not in the store at all. "
                    f"Rebuild the collection with "
                    f"'manage.py reindex_vectors --drop'."
                )
            )

        if not present:
            return not missing

        found, lost = self._findable_ids(collection, present)
        self.stdout.write(f"Reachable  : {found}/{len(present)} of the stored chunks")
        if lost:
            unreachable = sorted(
                {
                    titles.get(wanted[i]["document_id"], str(wanted[i]["document_id"]))
                    for i in lost
                }
            )
            self.stdout.write(
                self.style.ERROR(
                    f"{len(lost)} of them are stored but the search index cannot "
                    f"reach them, so the tutor cannot find that material. "
                    f"Rebuild the collection with "
                    f"'manage.py reindex_vectors --drop'."
                )
            )
            for title in unreachable:
                self.stdout.write(f"  unreachable: {title}")
            return False
        return not missing

    @staticmethod
    def _findable_ids(collection, ids: list[str]) -> tuple[int, list[str]]:
        """Return how many of the given ids the search index can reach."""
        found = 0
        lost: list[str] = []
        for vector_id in ids:
            record = collection.get(ids=[vector_id], include=["embeddings"])
            embeddings = record.get("embeddings")
            if embeddings is None or len(embeddings) == 0:
                lost.append(vector_id)
                continue
            vector = [float(x) for x in embeddings[0]]
            result = collection.query(
                query_embeddings=[vector],
                n_results=1,
                include=["distances"],
            )
            distances = (result.get("distances") or [[]])[0]
            distance = float(distances[0]) if distances else 1.0
            if distance < 1e-6:
                found += 1
            else:
                lost.append(vector_id)
        return found, lost

    # -- helpers --------------------------------------------------------
    def _check_findable(self, collection, sample_size: int, total: int):
        """Ask the index for each sampled vector by its own embedding.

        The sample is taken from both ends of the collection.  A collection
        whose index has drifted is usually only damaged at its *newest* end -
        the vectors that were written after the last write to the index - so
        a sample taken from the start alone reports a healthy collection
        while the tutor cannot find the most recent material.
        """
        batch = self._sample(collection, sample_size, total)
        ids = batch.get("ids") or []
        embeddings = batch.get("embeddings")
        if embeddings is None:
            return 0, 0, 0

        found = 0
        missing = 0
        for vector_id, embedding in zip(ids, embeddings):
            vector = list(embedding)
            result = collection.query(
                query_embeddings=[vector],
                n_results=1,
                include=["distances"],
            )
            distances = (result.get("distances") or [[]])[0]
            distance = float(distances[0]) if distances else 1.0
            # A hit at distance 0 is the vector itself (or an identical twin).
            if distance < 1e-6:
                found += 1
            else:
                missing += 1
        return found, len(ids), missing

    @staticmethod
    def _sample(collection, sample_size: int, total: int) -> dict:
        """Return the oldest and the newest vectors of the collection."""
        head = collection.get(limit=sample_size, include=["embeddings"])
        if total <= sample_size:
            return head

        tail = collection.get(
            offset=total - sample_size, limit=sample_size, include=["embeddings"]
        )
        head_pairs = list(zip(_as_list(head.get("ids")), _as_list(head.get("embeddings"))))
        seen = {i for i, _ in head_pairs}
        tail_pairs = [
            (i, v)
            for i, v in zip(_as_list(tail.get("ids")), _as_list(tail.get("embeddings")))
            if i not in seen
        ]
        pairs = head_pairs + tail_pairs
        return {
            "ids": [i for i, _ in pairs],
            "embeddings": [v for _, v in pairs],
        }

    def _other_collections(self, store) -> list[tuple[str, int]]:
        """List the other collections sitting in the ChromaDB directory."""
        import chromadb
        from chromadb.config import Settings as ChromaSettings

        from apps.ai_engine.chroma_lock import chroma_lock

        found: list[tuple[str, int]] = []
        with chroma_lock(store.path):
            client = chromadb.PersistentClient(
                path=store.path,
                settings=ChromaSettings(anonymized_telemetry=False, allow_reset=True),
            )
            for collection in client.list_collections():
                if collection.name == store.collection_name:
                    continue
                try:
                    found.append((collection.name, collection.count()))
                except Exception:  # noqa: BLE001
                    found.append((collection.name, -1))
        return found


def _as_list(value) -> list:
    """Return a value as a plain list.

    ChromaDB answers with NumPy arrays for the embeddings, and a NumPy array
    cannot be tested for truth, so ``value or []`` is not an option here.
    """
    if value is None:
        return []
    return list(value)
