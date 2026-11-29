"""Seed the accounts and study material used by the Playwright suite.

Usage::

    E2E_PASSWORD=... python manage.py seed_e2e [--skip-documents]

Creates (or updates) three email-verified accounts that have accepted the
terms: ``e2e_student``, ``e2e_staff`` (``is_staff``, never a superuser) and
``e2e_friend``.  All three get the password from ``E2E_PASSWORD``; there is
deliberately no default, so the command cannot create accounts with a
published password.  It refuses to run unless ``DEBUG`` is on or
``E2E_ALLOW=1`` is set.

``e2e_student`` also gets a course with a short TXT document and a
three-page PDF, both processed through the normal pipeline
(:func:`apps.documents.queue.enqueue_processing`), so the reader, the tutor
and quiz generation have material from the first test on.

``e2e_showcase`` gets the showcase course of the live demo ("BIO 101 -
Photosynthesis": slide PDFs, notes, a Bangla handout, the concept map and a
ten-day study history; :mod:`apps.learner.showcase.seed`), rebuilt on every
run so ``e2e/contribution.spec.js`` always starts from the same history.
``e2e_showcase_quiz`` (desktop) and ``e2e_showcase_quiz_m`` (phone) get copies: the journeys take their demo quiz,
which moves its mastery, so the map they check on ``e2e_showcase`` stays put.

Running the command again is safe: accounts are updated in place, the
course and documents are reused, and only documents that are not ready are
queued again (the showcase course is rebuilt).
"""

from __future__ import annotations

import io
import os

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.files.base import ContentFile
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from apps.accounts.services import record_email_verification
from apps.courses.models import Course
from apps.documents.models import Document
from apps.documents.queue import enqueue_processing

#: username -> (full name, is_staff).  Distinct first names: study groups
#: and share links show other students by first name only.
ACCOUNTS = {
    "e2e_student": ("Stella Student", False),
    "e2e_staff": ("Stan Staff", True),
    "e2e_friend": ("Frida Friend", False),
    "e2e_showcase": ("Shapla Showcase", False),
    "e2e_showcase_quiz": ("Quinn Quiz", False),
    # The phone project's own copy: the demo quiz moves mastery once, so desktop and phone each need one.
    "e2e_showcase_quiz_m": ("Mona Quiz", False),
}

COURSE_CODE = "E2E101"
COURSE_TITLE = "E2E Biology"

TXT_TITLE = "Photosynthesis notes"
TXT_BODY = """Photosynthesis

Photosynthesis is the process by which green plants use sunlight, water and
carbon dioxide to make glucose and release oxygen. It takes place in the
chloroplasts, which contain the green pigment chlorophyll.

The light-dependent reactions happen in the thylakoid membranes. They split
water, release oxygen and produce ATP and NADPH.

The Calvin cycle happens in the stroma. It uses ATP and NADPH to fix carbon
dioxide into glucose. The enzyme RuBisCO catalyses the first step of carbon
fixation.

Cellular respiration is the reverse process: cells break glucose down in the
mitochondria to release energy as ATP.
"""

PDF_TITLE = "Cell biology handout"
PDF_PAGES = [
    ("Cell biology handout", [
        "The cell is the basic unit of life. Every living organism is made of",
        "one or more cells, and new cells come from existing cells.",
    ]),
    ("Page two: organelles", [
        "The nucleus stores the genetic material of the cell as DNA.",
        "Mitochondria release energy from glucose through cellular respiration.",
        "Ribosomes build proteins from amino acids.",
    ]),
    ("Page three: membranes", [
        "The cell membrane is a phospholipid bilayer that controls what",
        "enters and leaves the cell. Diffusion and osmosis move molecules",
        "across it without energy; active transport needs ATP.",
    ]),
]


class Command(BaseCommand):
    help = (
        "Create the e2e_student / e2e_staff / e2e_friend accounts (password "
        "from E2E_PASSWORD) and a course with processed documents for the "
        "Playwright suite.  Refuses unless DEBUG or E2E_ALLOW=1."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--skip-documents",
            action="store_true",
            help="Create only the accounts and the course, no documents.",
        )

    def handle(self, *args, **options):
        if not (settings.DEBUG or os.environ.get("E2E_ALLOW") == "1"):
            raise CommandError(
                "Refusing to create test accounts: set DEBUG or E2E_ALLOW=1 "
                "(only on a throwaway end-to-end database)."
            )
        password = (os.environ.get("E2E_PASSWORD") or "").strip()
        if not password:
            raise CommandError("Set E2E_PASSWORD to the password of the test accounts.")

        users = {name: self._ensure_user(name, password) for name in ACCOUNTS}
        if options["skip_documents"]:
            self._ensure_course(users["e2e_student"])
        else:
            self._ensure_material(users["e2e_student"])
            self._ensure_showcase(users["e2e_showcase"])
            self._ensure_showcase(users["e2e_showcase_quiz"])
            self._ensure_showcase(users["e2e_showcase_quiz_m"])
        self.stdout.write(self.style.SUCCESS(
            f"End-to-end accounts ready: {', '.join(ACCOUNTS)} (password from E2E_PASSWORD)."
        ))

    # -- accounts ---------------------------------------------------------

    def _ensure_user(self, username: str, password: str):
        full_name, is_staff = ACCOUNTS[username]
        User = get_user_model()
        with transaction.atomic():
            user, created = User.objects.get_or_create(
                username=username,
                defaults={"email": f"{username}@e2e.studymate.test", "full_name": full_name},
            )
            user.set_password(password)
            user.full_name = full_name
            user.is_staff = is_staff
            user.is_superuser = False
            user.is_active = True
            user.failed_login_attempts = 0
            user.locked_until = None
            now = timezone.now()
            user.terms_accepted_at = user.terms_accepted_at or now
            user.onboarding_dismissed_at = user.onboarding_dismissed_at or now
            user.save()
        record_email_verification(user)
        self.stdout.write(f"{'Created' if created else 'Updated'} {username}.")
        return user

    # -- study material ---------------------------------------------------

    def _ensure_showcase(self, user):
        from apps.learner.showcase.seed import seed

        result = seed(user, reset=True, log=self.stdout.write)
        self.stdout.write(f"Showcase course for {user.username}: {result.concepts} concepts, {result.edges} edges.")

    def _ensure_course(self, user):
        course, _ = Course.objects.get_or_create(
            owner=user,
            code=COURSE_CODE,
            defaults={
                "title": COURSE_TITLE,
                "description": "Seeded course for the end-to-end suite.",
                "color": "emerald",
            },
        )
        return course

    def _ensure_material(self, user):
        course = self._ensure_course(user)
        self._ensure_document(
            user, course, TXT_TITLE, "photosynthesis-notes.txt", "txt",
            TXT_BODY.encode("utf-8"),
        )
        self._ensure_document(
            user, course, PDF_TITLE, "cell-biology-handout.pdf", "pdf", self._build_pdf(),
        )

    def _ensure_document(self, user, course, title, filename, file_type, payload):
        document = Document.objects.filter(owner=user, course=course, title=title).first()
        if document is None:
            document = Document(
                owner=user,
                course=course,
                title=title,
                original_filename=filename,
                file_type=file_type,
                file_size=len(payload),
            )
            document.file.save(filename, ContentFile(payload), save=True)
        elif document.status == Document.Status.READY:
            self.stdout.write(f"Document {title!r} is ready.")
            return document
        enqueue_processing(document)
        document.refresh_from_db()
        self.stdout.write(f"Document {title!r}: {document.status}.")
        return document

    @staticmethod
    def _build_pdf() -> bytes:
        """A three-page PDF, so the reader can jump to ``?page=2``."""
        from reportlab.lib.pagesizes import letter
        from reportlab.pdfgen import canvas

        buffer = io.BytesIO()
        pdf = canvas.Canvas(buffer, pagesize=letter)
        for heading, lines in PDF_PAGES:
            pdf.setFont("Helvetica-Bold", 16)
            pdf.drawString(56, 740, heading)
            pdf.setFont("Helvetica", 12)
            y = 710
            for line in lines:
                pdf.drawString(56, y, line)
                y -= 20
            pdf.showPage()
        pdf.save()
        return buffer.getvalue()
