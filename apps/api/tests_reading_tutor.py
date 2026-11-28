"""Read with the tutor: questions asked from the reader's tutor panel carry the open
document and page (``document`` + ``page`` on ask / ask_stream).

* validation: the document must be readable (owner or class member) and in the chat's
  course, the page within the document;
* retrieval: "this page" means the open page; other questions search the open document
  first (the page and its neighbours first), then the whole course;
* the prompt gets the page's text after the tutor's instructions (never in the question);
* without the two fields nothing changes;
* one chat per document (POST /api/chats/reading/), listed with the other chats.
"""

from __future__ import annotations

import io
import json
import textwrap
from unittest import mock

from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from rest_framework.test import APIClient

from apps.ai_engine.gemini_client import GeminiClient, _QUESTION_TERMINATORS, _extract_section
from apps.chat.models import ChatSession
from apps.courses.models import CourseMembership
from apps.documents.models import Document
from apps.learner.tests.factories import make_course, make_user

BOOK_PAGES = [
    "Mitochondria are the powerhouse of the cell. They produce ATP through cellular respiration "
    "on the folded inner membrane called cristae.",
    "Ribosomes translate messenger RNA into proteins. Translation starts at the start codon and "
    "ends at a stop codon, while transfer RNA brings the amino acids.",
    "The Golgi apparatus packages proteins into vesicles and ships them to the cell membrane. "
    "Vesicles bud from its trans face.",
    "Lysosomes digest worn-out organelles with hydrolytic enzymes at an acidic pH. "
    "Autophagy recycles the parts.",
    "Ribosome review: ribosomes are made of ribosomal RNA and proteins. Ribosomes read codons. "
    "Free ribosomes float in the cytoplasm and bound ribosomes sit on the rough endoplasmic reticulum.",
]
NOTES = ("Photosynthesis\n\nChlorophyll absorbs red and blue light in the chloroplast and reflects green "
         "light. The light-dependent reactions make ATP and NADPH in the thylakoid.")


def make_pages_pdf(pages: list[str]) -> bytes:
    """A PDF with one page per string (a text layer the extractor reads)."""
    from reportlab.lib.pagesizes import letter
    from reportlab.pdfgen import canvas

    buffer = io.BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=letter)
    for text in pages:
        y = 720
        for line in textwrap.wrap(text, 85):
            pdf.drawString(72, y, line)
            y -= 16
        pdf.showPage()
    pdf.save()
    return buffer.getvalue()


def client_for(user):
    client = APIClient()
    client.force_authenticate(user)
    return client


def _events(response) -> list[dict]:
    body = b"".join(response.streaming_content).decode("utf-8")
    return [json.loads(line[6:]) for line in body.splitlines() if line.startswith("data: ")]


def _done(events) -> dict:
    return next(e for e in events if e.get("done"))["answer"]


class _Recorder:
    """Stands in for the model: records each tutor prompt and answers with one cited line."""

    def __init__(self, answer="Ribosomes translate messenger RNA into proteins [1]."):
        self.prompts: list[str] = []
        self.answer = answer

    def stream(self, prompt, **kwargs):
        self.prompts.append(prompt)
        yield self.answer

    def generate(self, prompt, **kwargs):
        self.prompts.append(prompt)
        return self.answer, 10, 5


@override_settings(CELERY_USE_BROKER=False, CELERY_TASK_ALWAYS_EAGER=True, TUTOR_VERIFY_ENABLED=False)
class ReadingTutorTestCase(TestCase):
    def setUp(self):
        cache.clear()
        self.owner, self.member, self.stranger = make_user("rt_owner"), make_user("rt_member"), make_user("rt_stranger")
        self.course = make_course(self.owner, code="BIO 101", title="Cell biology")
        self.api = client_for(self.owner)
        self.book = self.upload(self.course, "organelles.pdf", make_pages_pdf(BOOK_PAGES), "application/pdf",
                                "Cell organelles")
        self.notes = self.upload(self.course, "photosynthesis.txt", NOTES.encode(), "text/plain", "Photosynthesis notes")
        self.session = ChatSession.objects.create(user=self.owner, course=self.course, title="Chat")
        patcher = mock.patch("apps.api.chat_web.search_web", side_effect=AssertionError("searched the web"))
        patcher.start()
        self.addCleanup(patcher.stop)

    def upload(self, course, filename, data, mime, title):
        response = self.api.post(
            reverse("api:document-upload"),
            {"course": str(course.id), "title": title, "file": SimpleUploadedFile(filename, data, content_type=mime)},
            format="multipart",
        )
        self.assertEqual(response.status_code, 201, response.data)
        from apps.documents.tasks import process_document_task

        process_document_task(str(response.data["id"]))
        document = Document.objects.get(pk=response.data["id"])
        self.assertEqual(document.status, Document.Status.READY)
        return document

    def ask(self, question, *, session=None, client=None, course=None, stream=True, **extra):
        session = session or self.session
        name = "api:chat-ask-stream" if stream else "api:chat-ask"
        response = (client or self.api).post(
            reverse(name, args=[str(session.id)]),
            {"question": question, "course": str((course or self.course).id), **extra}, format="json",
        )
        return response

    def ask_events(self, question, **kwargs):
        response = self.ask(question, **kwargs)
        self.assertEqual(response.status_code, 200, getattr(response, "data", None))
        return _events(response)

    def reading(self, page=2, document=None):
        return {"document": str((document or self.book).id), "page": page}

    def join(self):
        code = self.api.post(f"/api/courses/{self.course.pk}/sharing/").data["join_code"]
        joined = client_for(self.member).post("/api/classes/join/", {"code": code}, format="json")
        self.assertEqual(joined.status_code, 201, joined.data)


class ReadingValidationTests(ReadingTutorTestCase):
    def test_the_owner_asks_about_the_open_page(self):
        answer = _done(self.ask_events("Explain this page", **self.reading(2)))
        self.assertEqual(answer["answer_status"], "grounded")
        self.assertEqual(answer["metadata"]["reading"], {"document": str(self.book.id), "page": 2})

    def test_an_unknown_document_is_not_found_on_both_endpoints(self):
        for stream in (True, False):
            response = self.ask("Explain this page", stream=stream,
                                document="00000000-0000-0000-0000-000000000000", page=1)
            self.assertEqual(response.status_code, 404, stream)
            self.assertEqual(response.data["error"]["code"], "document_not_found")
            response = self.ask("Explain this page", stream=stream, document="not-a-uuid", page=1)
            self.assertEqual(response.status_code, 400, stream)

    def test_someone_elses_document_is_not_found(self):
        theirs = make_course(self.stranger, code="X 1", title="Theirs")
        secret = Document.objects.create(owner=self.stranger, course=theirs, title="Secret", file="x/secret.pdf",
                                         file_type="pdf", status=Document.Status.READY, page_count=3)
        response = self.ask("Explain this page", document=str(secret.id), page=1)
        self.assertEqual(response.status_code, 404)
        self.assertNotIn("Secret", json.dumps(response.data))

    def test_a_document_of_another_course_does_not_match_the_chat(self):
        other = make_course(self.owner, code="BIO 102", title="Genetics")
        elsewhere = Document.objects.create(owner=self.owner, course=other, title="Genes", file="x/genes.pdf",
                                            file_type="pdf", status=Document.Status.READY, page_count=2)
        response = self.ask("Explain this page", document=str(elsewhere.id), page=1)
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.data["error"]["code"], "document_mismatch")

    def test_the_page_must_be_a_page_of_the_document(self):
        for page in (0, -1, "two", 6, 999):
            response = self.ask("Explain this page", document=str(self.book.id), page=page)
            self.assertEqual(response.status_code, 400, page)
        response = self.ask("Explain this page", stream=False, document=str(self.book.id), page=6)
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.data["error"]["code"], "invalid_page")
        # A page needs its document.
        response = self.ask("Explain this page", page=2)
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.data["error"]["code"], "invalid_page")

    def test_a_class_member_reads_the_owners_document_with_the_tutor(self):
        self.join()
        session = ChatSession.objects.create(user=self.member, course=self.course, title="Mine")
        answer = _done(self.ask_events("Explain this page", session=session, client=client_for(self.member),
                                       **self.reading(2)))
        self.assertEqual(answer["answer_status"], "grounded")
        self.assertTrue(answer["citations"])
        self.assertEqual({(c["document"], c["page_number"]) for c in answer["citations"]}, {(str(self.book.id), 2)})

    def test_a_stranger_cannot_read_the_document_through_their_own_chat(self):
        theirs = make_course(self.stranger, code="X 1", title="Theirs")
        session = ChatSession.objects.create(user=self.stranger, course=theirs, title="Mine")
        response = self.ask("Explain this page", session=session, client=client_for(self.stranger), course=theirs,
                            **self.reading(2))
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.data["error"]["code"], "document_not_found")

    def test_small_talk_is_still_a_template_reply_while_reading(self):
        recorder = _Recorder()
        with mock.patch.object(GeminiClient, "generate_stream", recorder.stream):
            answer = _done(self.ask_events("thanks", **self.reading(2)))
        self.assertEqual(answer["answer_status"], "conversation")
        self.assertEqual(recorder.prompts, [])


class ReadingRetrievalTests(ReadingTutorTestCase):
    def test_this_page_means_the_open_page(self):
        answer = _done(self.ask_events("Explain this page", **self.reading(2)))
        self.assertTrue(answer["citations"])
        self.assertEqual({(c["document"], c["page_number"]) for c in answer["citations"]}, {(str(self.book.id), 2)})
        # The quick actions word it the same way.
        for question in ("Summarise this page", "Key terms on this page",
                         "Quiz me on this page: ask me 2-3 short questions, one at a time."):
            answer = _done(self.ask_events(question, **self.reading(4)))
            self.assertEqual({c["page_number"] for c in answer["citations"]}, {4}, question)
            self.assertEqual({c["document"] for c in answer["citations"]}, {str(self.book.id)}, question)

    def test_this_page_does_not_need_the_vector_store(self):
        # Seen on the e2e server: a document whose vectors were missing fell back to a topic search.
        from apps.ai_engine.vector_store import VectorStore

        with mock.patch.object(VectorStore, "chunks_in_scope", return_value=[]), \
                mock.patch.object(VectorStore, "query", return_value=[]):
            answer = _done(self.ask_events("Explain this page.", **self.reading(2)))
        self.assertEqual(answer["answer_status"], "grounded")
        self.assertEqual({(c["document"], c["page_number"]) for c in answer["citations"]}, {(str(self.book.id), 2)})

    def test_without_the_reader_this_page_is_no_page_at_all(self):
        # "Summarise this page" in the course tutor: an overview of the course, as before.
        answer = _done(self.ask_events("Summarise this page"))
        self.assertNotIn("reading", answer["metadata"])
        self.assertEqual({c["document"] for c in answer["citations"]}, {str(self.book.id), str(self.notes.id)})

    def test_a_topic_question_searches_the_open_document_with_its_page_first(self):
        answer = _done(self.ask_events("What do ribosomes do?", **self.reading(2)))
        self.assertEqual(answer["answer_status"], "grounded")
        pages = [c["page_number"] for c in answer["citations"]]
        self.assertEqual({c["document"] for c in answer["citations"]}, {str(self.book.id)})
        self.assertEqual(pages[0], 2, pages)
        self.assertIn(5, pages)

    def test_a_question_the_document_does_not_answer_falls_back_to_the_course(self):
        answer = _done(self.ask_events("What does chlorophyll absorb?", **self.reading(2)))
        self.assertEqual(answer["answer_status"], "grounded")
        self.assertIn(str(self.notes.id), {c["document"] for c in answer["citations"]})

    def test_an_explicit_page_of_the_open_document(self):
        answer = _done(self.ask_events("explain page 3", **self.reading(1)))
        self.assertEqual({(c["document"], c["page_number"]) for c in answer["citations"]}, {(str(self.book.id), 3)})

    def test_this_page_is_never_a_follow_up_of_the_last_answer(self):
        # "Explain this page." reads like a follow-up ("explain it"); in the reader it is the open page.
        for stream in (True, False):
            self.ask("What does chlorophyll absorb?", stream=stream, **self.reading(2))
            response = self.ask("Explain this page.", stream=stream, **self.reading(3))
            if stream:
                events = _events(response)
                self.assertFalse([e for e in events if (e.get("retrieval_query") or {}).get("method") == "follow_up"])
                answer = _done(events)
            else:
                answer = response.data["answer"]
            self.assertNotIn("follow_up", answer["metadata"])
            self.assertEqual({c["page_number"] for c in answer["citations"]}, {3}, stream)


class ReadingPromptTests(ReadingTutorTestCase):
    def test_the_page_text_follows_the_instructions_and_stays_out_of_the_question(self):
        recorder = _Recorder()
        with mock.patch.object(GeminiClient, "generate_stream", recorder.stream):
            answer = _done(self.ask_events("What do ribosomes do?", **self.reading(2)))
        self.assertEqual(answer["answer_status"], "grounded")
        prompt = recorder.prompts[-1]
        note = prompt.index("The student is reading page 2 of")
        self.assertGreater(note, prompt.index("Using only the passages above"))
        self.assertIn("Cell organelles", prompt[note:])
        self.assertIn("transfer RNA brings the amino acids", prompt[note:])
        self.assertEqual(_extract_section(prompt, "STUDENT QUESTION:", _QUESTION_TERMINATORS), "What do ribosomes do?")

    def test_the_answer_without_streaming_gets_the_page_too(self):
        recorder = _Recorder()
        with mock.patch.object(GeminiClient, "generate_with_usage", recorder.generate):
            response = self.ask("Explain this page", stream=False, **self.reading(2))
        self.assertEqual(response.status_code, 200, response.data)
        answer = response.data["answer"]
        self.assertEqual(answer["answer_status"], "grounded")
        self.assertEqual(answer["metadata"]["reading"], {"document": str(self.book.id), "page": 2})
        self.assertEqual({c["page_number"] for c in answer["citations"]}, {2})
        self.assertIn("The student is reading page 2 of", recorder.prompts[-1])

    def test_without_the_reader_the_prompt_is_as_before(self):
        recorder = _Recorder()
        with mock.patch.object(GeminiClient, "generate_stream", recorder.stream):
            answer = _done(self.ask_events("What do ribosomes do?"))
        self.assertNotIn("The student is reading", recorder.prompts[-1])
        self.assertNotIn("reading", answer["metadata"])
        # The whole course is searched as before: the review page ranks with the others.
        self.assertIn(5, [c["page_number"] for c in answer["citations"]])


class ReadingChatSessionTests(ReadingTutorTestCase):
    url = "/api/chats/reading/"

    def test_one_chat_per_document_reused_and_listed(self):
        created = self.api.post(self.url, {"document": str(self.book.id)}, format="json")
        self.assertEqual(created.status_code, 201, created.data)
        self.assertEqual(created.data["title"], "Reading: Cell organelles")
        self.assertEqual(str(created.data["document"]), str(self.book.id))
        self.assertEqual(str(created.data["course"]), str(self.course.id))
        again = self.api.post(self.url, {"document": str(self.book.id)}, format="json")
        self.assertEqual((again.status_code, again.data["id"]), (200, created.data["id"]))
        listed = self.api.get("/api/chats/").data
        rows = listed["results"] if isinstance(listed, dict) else listed
        self.assertIn(created.data["id"], [row["id"] for row in rows])
        only = self.api.get(f"/api/chats/?document={self.book.id}").data
        only = only["results"] if isinstance(only, dict) else only
        self.assertEqual([row["id"] for row in only], [created.data["id"]])

    def test_a_document_chat_cannot_be_made_through_the_plain_create(self):
        response = self.api.post("/api/chats/", {"course": str(self.course.id), "document": str(self.book.id)},
                                 format="json")
        self.assertEqual(response.status_code, 201)
        self.assertIsNone(ChatSession.objects.get(pk=response.data["id"]).document_id)

    def test_members_get_their_own_document_chat_and_strangers_none(self):
        self.join()
        mine = client_for(self.member).post(self.url, {"document": str(self.book.id)}, format="json")
        self.assertEqual(mine.status_code, 201, mine.data)
        session = ChatSession.objects.get(pk=mine.data["id"])
        self.assertEqual((session.user_id, session.course_id), (self.member.id, self.course.id))
        self.assertEqual(client_for(self.stranger).post(self.url, {"document": str(self.book.id)},
                                                         format="json").status_code, 404)
        self.assertEqual(self.api.post(self.url, {"document": "nope"}, format="json").status_code, 404)
        self.assertEqual(self.api.post(self.url, {}, format="json").status_code, 400)
        CourseMembership.objects.filter(user=self.member).delete()
        self.assertEqual(client_for(self.member).post(self.url, {"document": str(self.book.id)},
                                                       format="json").status_code, 404)

    def test_deleting_the_document_keeps_the_conversation(self):
        doc = Document.objects.create(owner=self.owner, course=self.course, title="Gone", file="x/gone.pdf",
                                      file_type="pdf", status=Document.Status.READY, page_count=1)
        session = ChatSession.objects.create(user=self.owner, course=self.course, title="Reading: Gone", document=doc)
        doc.delete()
        session.refresh_from_db()
        self.assertIsNone(session.document_id)
