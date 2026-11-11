"""Document and Chunk models.

``Document`` holds metadata and the stored file for one uploaded study
material.  ``Chunk`` holds the extracted text fragments of that document
together with their page/slide number; the corresponding vector lives in
ChromaDB, tagged with the same identifiers so the two stores stay in sync.
"""

from __future__ import annotations

import uuid

from django.conf import settings
from django.core.validators import FileExtensionValidator
from django.db import models
from django.utils import timezone


class Document(models.Model):
    """An uploaded study material."""

    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        PROCESSING = "processing", "Processing"
        READY = "ready", "Ready"
        FAILED = "failed", "Failed"

    class FileType(models.TextChoices):
        PDF = "pdf", "PDF"
        DOCX = "docx", "DOCX"
        PPTX = "pptx", "PPTX"
        TXT = "txt", "TXT"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="documents",
    )
    course = models.ForeignKey(
        "courses.Course",
        on_delete=models.CASCADE,
        related_name="documents",
    )
    title = models.CharField(max_length=255)
    original_filename = models.CharField(max_length=255)
    file = models.FileField(
        upload_to="documents/%Y/%m/",
        validators=[FileExtensionValidator(["pdf", "docx", "pptx", "txt"])],
    )
    file_type = models.CharField(max_length=10, choices=FileType.choices)
    file_size = models.PositiveIntegerField(default=0, help_text="Size in bytes.")
    checksum = models.CharField(max_length=64, blank=True, db_index=True)

    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING)
    status_message = models.CharField(max_length=500, blank=True)
    progress = models.PositiveSmallIntegerField(default=0, help_text="Percent complete, 0-100.")

    page_count = models.PositiveIntegerField(default=0)
    chunk_count = models.PositiveIntegerField(default=0)
    word_count = models.PositiveIntegerField(default=0)
    embedded = models.BooleanField(
        default=False,
        help_text="True once embeddings are written to ChromaDB.",
    )

    # Auto-generated on upload, once the document has been processed.
    summary = models.TextField(
        blank=True,
        default="",
        help_text="A short (2-3 sentence) auto-generated summary of the document.",
    )
    key_terms = models.JSONField(
        default=list,
        blank=True,
        help_text="Key terms extracted from the document.",
    )
    metadata = models.JSONField(
        default=dict,
        blank=True,
        help_text="Free-form document metadata, including the generated summary.",
    )

    processed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["owner", "course"]),
            models.Index(fields=["status"]),
            models.Index(fields=["owner", "course", "status"]),
        ]

    def __str__(self) -> str:
        return self.title

    def save(self, *args, **kwargs):
        if not self.title:
            self.title = self.original_filename or "Untitled document"
        super().save(*args, **kwargs)

    # -- helpers --------------------------------------------------------
    @property
    def is_ready(self) -> bool:
        return self.status == self.Status.READY

    @property
    def is_processing(self) -> bool:
        return self.status in {self.Status.PENDING, self.Status.PROCESSING}

    @property
    def extension(self) -> str:
        name = self.original_filename or self.file.name
        return f".{name.rsplit('.', 1)[-1].lower()}" if "." in name else ""

    def mark_failed(self, message: str) -> None:
        self.status = self.Status.FAILED
        self.status_message = message[:500]
        self.progress = 0
        self.save(update_fields=["status", "status_message", "progress"])


class Chunk(models.Model):
    """An extracted text fragment of a document."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    document = models.ForeignKey(
        "documents.Document",
        on_delete=models.CASCADE,
        related_name="chunks",
    )
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="chunks",
    )
    course = models.ForeignKey(
        "courses.Course",
        on_delete=models.CASCADE,
        related_name="chunks",
    )
    index = models.PositiveIntegerField(help_text="Zero-based order within the document.")
    text = models.TextField()
    page_number = models.PositiveIntegerField(
        default=1,
        help_text="Page for PDF/DOCX, slide for PPTX, line-block for TXT.",
    )
    char_start = models.PositiveIntegerField(default=0)
    char_end = models.PositiveIntegerField(default=0)
    token_estimate = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["document", "index"]
        constraints = [
            models.UniqueConstraint(
                fields=["document", "index"],
                name="unique_chunk_index_per_document",
            )
        ]
        indexes = [
            models.Index(fields=["owner", "course"]),
            models.Index(fields=["document", "page_number"]),
        ]

    def __str__(self) -> str:
        return f"{self.document.title} p{self.page_number} #{self.index}"

    @property
    def citation_label(self) -> str:
        """Human readable page/slide reference, e.g. ``Page 3`` or ``Slide 3``."""
        if self.document.file_type == Document.FileType.PPTX:
            return f"Slide {self.page_number}"
        if self.document.file_type == Document.FileType.TXT:
            return f"Section {self.page_number}"
        return f"Page {self.page_number}"


class DocumentHighlight(models.Model):
    """A user highlight/annotation on an extracted document page."""

    COLOR_CHOICES = [
        ("yellow", "Yellow"),
        ("green", "Green"),
        ("blue", "Blue"),
        ("pink", "Pink"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    document = models.ForeignKey(
        "Document", on_delete=models.CASCADE, related_name="highlights"
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="highlights"
    )
    page_number = models.PositiveIntegerField(default=1)
    text = models.TextField(help_text="The highlighted passage.")
    note = models.TextField(blank=True, help_text="Optional annotation.")
    color = models.CharField(max_length=10, choices=COLOR_CHOICES, default="yellow")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["page_number", "created_at"]
        indexes = [models.Index(fields=["document"]), models.Index(fields=["document", "page_number"])]

    def __str__(self) -> str:
        return self.text[:60]


class DocumentPage(models.Model):
    """Page-level text of a document, used for citation preview.

    Storing the full page text lets the citation preview show the complete
    passage a chunk was taken from, not only the chunk itself.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    document = models.ForeignKey(
        "documents.Document",
        on_delete=models.CASCADE,
        related_name="pages",
    )
    page_number = models.PositiveIntegerField()
    text = models.TextField()
    char_count = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["document", "page_number"]
        constraints = [
            models.UniqueConstraint(
                fields=["document", "page_number"],
                name="unique_page_per_document",
            )
        ]

    def __str__(self) -> str:
        return f"{self.document.title} - {self.page_number}"
