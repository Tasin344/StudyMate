"""Remove the vector files of collections that no longer exist.

Usage::

    python manage.py cleanup_vector_files

ChromaDB keeps the files of a collection in a directory named after the id
of each of its segments, and dropping a collection removes it from
ChromaDB's database *without* removing those files.  Every rebuild would
therefore leave the previous index behind, and the ChromaDB directory would
grow without bound.

This sweeps the ChromaDB directory for the files of collections that are no
longer in ChromaDB's database.  The files of a collection that is still open
are locked on Windows, so they are removed by the next run - or by running
this command while the application is stopped.

The files of a collection that still exists are never touched.
"""

from __future__ import annotations

from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = "Remove the vector files of collections that no longer exist."

    def handle(self, *args, **options):
        from django.conf import settings

        from apps.ai_engine.vector_store import VectorStore

        removed = VectorStore().prune_orphaned_segments()
        self.stdout.write(
            self.style.SUCCESS(
                f"Removed {removed} orphaned vector director"
                f"{'y' if removed == 1 else 'ies'} from {settings.CHROMA_DIR}."
            )
        )
