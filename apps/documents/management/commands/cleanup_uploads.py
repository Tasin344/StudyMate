"""Remove uploaded files that no document refers to.

Usage::

    python manage.py cleanup_uploads

A document's file is removed when the document is deleted, but a file can
still be left behind - if the row was deleted before that cleanup was
connected, if the deletion failed, or if the row was removed by something
that bypassed the ORM.  This sweeps the upload directory for files that no
document points at.

Files that a document still refers to are never touched.
"""

from __future__ import annotations

from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = "Remove uploaded files that no document refers to."

    def add_arguments(self, parser):
        parser.add_argument(
            "--prefix",
            default=None,
            help="Top-level storage prefix to sweep (default: documents).",
        )

    def handle(self, *args, **options):
        from django.core.files.storage import default_storage

        from apps.documents.cleanup import purge_orphan_files

        prefix = options.get("prefix")
        if prefix is None:
            prefix = "documents"

        removed = purge_orphan_files(prefix=prefix)
        backend = type(default_storage).__name__
        self.stdout.write(
            self.style.SUCCESS(
                f"Removed {removed} orphaned file(s) from {backend} (prefix: {prefix})."
            )
        )
