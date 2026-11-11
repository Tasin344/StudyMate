"""Create a demo account with a course, a document and some activity.

Usage::

    python manage.py seed_demo

The account is ``demo`` / ``studymate123`` and is created only if it does
not already exist.
"""

from __future__ import annotations

import io

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management.base import BaseCommand

from apps.courses.models import Course
from apps.documents.models import Document


class Command(BaseCommand):
    help = "Seed a demo student account with a course and an indexed document."

    def add_arguments(self, parser):
        parser.add_argument("--username", default="demo")
        parser.add_argument("--password", default="studymate123")

    def handle(self, *args, **options):
        from apps.documents.tasks import process_document_task

        username = options["username"]
        password = options["password"]

        User = get_user_model()
        user, created = User.objects.get_or_create(
            username=username,
            defaults={
                "email": f"{username}@studymate.test",
                "full_name": "Demo Student",
                "institution": "BUBT",
            },
        )
        user.set_password(password)
        user.save()
        self.stdout.write(
            self.style.SUCCESS(
                f"{'Created' if created else 'Updated'} user {username!r}."
            )
        )

        course, _ = Course.objects.get_or_create(
            owner=user,
            code="CSE401",
            defaults={
                "title": "Software Development IV",
                "description": (
                    "Retrieval-Augmented Generation, evaluation and LLM reliability."
                ),
                "semester": "8th",
                "instructor": "Md. Ashiqur Rahman",
                "color": "indigo",
            },
        )
        self.stdout.write(f"Course: {course.code} - {course.title}")

        if Document.objects.filter(owner=user, course=course).exists():
            self.stdout.write("Document already present; skipping upload.")
        else:
            payload = self._build_pdf()
            document = Document(
                owner=user,
                course=course,
                title="RAG Lecture Notes",
                original_filename="rag-lecture-notes.pdf",
                file_type="pdf",
                file_size=len(payload),
            )
            document.file.save(
                "rag-lecture-notes.pdf",
                SimpleUploadedFile("rag-lecture-notes.pdf", payload),
                save=True,
            )
            result = process_document_task(str(document.id))
            self.stdout.write(f"Indexed document: {result}")

        self.stdout.write("")
        self.stdout.write(self.style.SUCCESS("Sign in with:"))
        self.stdout.write(f"  username: {username}")
        self.stdout.write(f"  password: {password}")

    @staticmethod
    def _build_pdf() -> bytes:
        """Build the demo lecture-notes PDF."""
        from reportlab.lib.pagesizes import letter
        from reportlab.pdfgen import canvas

        buffer = io.BytesIO()
        pdf = canvas.Canvas(buffer, pagesize=letter)

        lines = [
            ("Retrieval Augmented Generation", 15),
            ("Grounding answers in a student's own material", 12),
            ("", 0),
            ("Problem: general purpose LLM assistants can produce fluent but", 11),
            ("incorrect statements. Students cannot verify where an answer came", 11),
            ("from, and there is no course-wise organisation or progress tracking.", 11),
            ("", 0),
            ("Retrieval Augmented Generation combines a retriever with a generator.", 12),
            ("The retriever finds relevant passages from a trusted document", 11),
            ("collection and supplies them to the language model as context.", 11),
            ("", 0),
            ("Chunking splits a long document into overlapping fragments so that", 11),
            ("each fragment keeps an accurate page number for citation.", 11),
            ("", 0),
            ("Vector databases store embeddings. Cosine similarity ranks the", 12),
            ("most relevant passages for a question. A similarity threshold", 11),
            ("decides whether the material actually contains the answer.", 11),
            ("", 0),
            ("Evaluation compares RAG against a plain LLM baseline on answer", 12),
            ("correctness, retrieval hit rate, refusal accuracy and latency.", 11),
        ]

        y = 760
        for text, size in lines:
            if size:
                pdf.setFont("Helvetica-Bold" if size >= 15 else "Helvetica", size)
                pdf.drawString(56, y, text)
            y -= size + 8 if size else 10

        pdf.showPage()
        pdf.save()
        return buffer.getvalue()
