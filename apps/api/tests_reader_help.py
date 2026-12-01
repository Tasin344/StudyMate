"""The reader's tutor answers specific questions about the open page, and its videos match the page.

The report (a student reading a Bangla maths model question paper): "the AI tutor couldn't read
the material properly, so it couldn't answer specific questions, and the suggested videos were
about something different". What the logs and the stored chats showed:

* specific questions ("what is the position vector of D?", "how do I find the domain of
  f(x) = ln(5 - x)?") found no passage by their words in the Bangla text (9 of 16 probes), so
  the model never saw the page and the web answered instead;
* "Videos on this" under "Summarise this page" searched YouTube for "Summarise this page
  Pattern recognition" - the button's words plus the course title, not the page's topic;
* "videos are wrong" was searched on the web (tips for fixing YouTube playback);
* the course's concept map still held names read from the paper's old garbled text layer
  ("লগািরদম"), because the map was not rebuilt when the document was re-read.
"""

from __future__ import annotations

import io
from unittest import mock

from django.core.files.base import ContentFile
from django.utils import timezone

from apps.ai_engine.gemini_client import GeminiClient
from apps.api.tests_reading_tutor import ReadingTutorTestCase, _done, _Recorder, client_for, make_pages_pdf
from apps.chat.models import Message
from apps.documents.models import Document
from apps.learner.models import Concept, ConceptMap
from apps.learner.tests.factories import make_course

BANGLA_NOTES = ("চক্রক্রমিক রাশি: কোনো রাশির চলকগুলো চক্রাকারে বদলালে যদি রাশিটি অপরিবর্তিত থাকে, "
                "তবে রাশিটিকে চক্রক্রমিক রাশি বলে। যেমন a²b + b²c + c²a একটি চক্রক্রমিক রাশি।")
PAPER_PAGES = [
    "Model question paper - Mathematics. Page one. 1. Which expression is cyclic but not symmetric? "
    "(a) a2 + b2 + c2 (b) ab + bc + ca (c) a2b + b2c + c2a (d) a3 + b3 + c3. "
    "2. Which is a factor of p(x) = x3 - 6x2 + 11x - 6? (a) x + 1 (b) x - 1 (c) x + 2 (d) x - 6.",
    "Page two. 3. Find the domain of f(x) = ln(5 - x). 4. In the figure D and E are the midpoints of AB "
    "and AC. What is the position vector of D? (a) (a + b)/2 (b) (a - b)/2 (c) (b - a)/2 (d) (b + c)/2.",
    "Page three. 5. Factorise G(a, b, c) = (a - b)3 + (b - c)3 + (c - a)3. 6. Find the magnitude of AB.",
    "Page four. 7. Show that log of 9 to the base root 3 is 4. 8. Solve 2x times 4x = 64.",
    "Page five. 9. Find the range of f(x) = root(16 - x2). 10. Prove that a to the log a x is x.",
]
SOLVED = "### 2. Which is a factor of p(x)?\nPut x = 1: p(1) = 0, so **(b) x − 1**.\n"


class _SolveRecorder:
    """Stands in for Gemini reading a file: records the prompt, the files and the system prompt."""

    def __init__(self, answer=SOLVED):
        self.calls: list[dict] = []
        self.answer = answer

    def stream_gemini(self, prompt, *, files=None, system_instruction=None, **kwargs):
        self.calls.append({"prompt": prompt, "files": files or [], "system": system_instruction or ""})
        yield self.answer


class ReaderHelpTestCase(ReadingTutorTestCase):
    def setUp(self):
        super().setUp()
        self.paper = self.upload(self.course, "Math_Model_Question.pdf", make_pages_pdf(PAPER_PAGES),
                                 "application/pdf", "Math model question paper")
        for patcher in (mock.patch("apps.learner.videos.fetch_candidates", return_value=[]),):
            patcher.start()
            self.addCleanup(patcher.stop)

    def solve_recorder(self, answer=SOLVED):
        recorder = _SolveRecorder(answer)
        patcher = mock.patch.object(GeminiClient, "stream_gemini", recorder.stream_gemini)
        patcher.start()
        self.addCleanup(patcher.stop)
        return recorder


class AnswersFromTheOpenPageTests(ReaderHelpTestCase):
    def test_a_question_whose_words_are_not_on_the_page_is_answered_from_the_page(self):
        # English question, Bangla page: no shared word, so the search finds nothing anywhere.
        bangla = self.upload(self.course, "cyclic.txt", BANGLA_NOTES.encode(), "text/plain", "বীজগণিত নোট")
        recorder = _Recorder("A cyclic expression stays the same when its variables are rotated [1].")
        with mock.patch.object(GeminiClient, "generate_stream", recorder.stream):
            answer = _done(self.ask_events("What is rotational invariance?", **self.reading(1, bangla)))
        self.assertEqual(answer["answer_status"], "grounded")  # not the web (setUp: the web raises)
        self.assertEqual({(c["document"], c["page_number"]) for c in answer["citations"]}, {(str(bangla.id), 1)})
        self.assertIn("চক্রক্রমিক রাশি", recorder.prompts[-1])
        self.assertIn("The student is reading page 1 of", recorder.prompts[-1])

    def test_the_open_page_comes_with_answers_found_elsewhere_in_the_course(self):
        recorder = _Recorder("Chlorophyll absorbs red and blue light [1].")
        with mock.patch.object(GeminiClient, "generate_stream", recorder.stream):
            answer = _done(self.ask_events("What does chlorophyll absorb?", **self.reading(2)))
        self.assertEqual(answer["answer_status"], "grounded")
        passages = recorder.prompts[-1].split("STUDENT QUESTION:")[0]
        self.assertIn("Chlorophyll absorbs red and blue light", passages)
        self.assertIn("transfer RNA brings the amino acids", passages)  # page 2 of the open book


class QuestionPaperInTheReaderTests(ReaderHelpTestCase):
    def test_a_question_of_the_paper_is_worked_out_from_the_open_pages(self):
        recorder = self.solve_recorder()
        answer = _done(self.ask_events("What is the answer to question 2?", **self.reading(1, self.paper)))
        self.assertEqual(answer["answer_status"], Message.AnswerStatus.SOLUTION)
        self.assertEqual(answer["metadata"]["solve"]["document"], str(self.paper.id))
        self.assertEqual(answer["metadata"]["reading"], {"document": str(self.paper.id), "page": 1})
        call = recorder.calls[-1]
        self.assertIn("What is the answer to question 2?", call["prompt"])
        self.assertIn("page 1", call["prompt"])
        self.assertIn("only", call["system"].lower())  # answers what was asked, not the whole paper

    def test_the_model_gets_the_open_page_and_its_neighbours_not_the_whole_file(self):
        from pypdf import PdfReader

        recorder = self.solve_recorder()
        _done(self.ask_events("What is the position vector of D?", **self.reading(3, self.paper)))
        data, mime = recorder.calls[-1]["files"][0]
        self.assertEqual(mime, "application/pdf")
        pages = [page.extract_text() for page in PdfReader(io.BytesIO(data)).pages]
        self.assertEqual(len(pages), 3)
        self.assertIn("Page two", pages[0])
        self.assertIn("Page three", pages[1])
        self.assertIn("Page four", pages[2])
        self.assertIn("pages 2-4", recorder.calls[-1]["prompt"])
        self.assertIn("reading page 3", recorder.calls[-1]["prompt"])

    def test_questions_in_words_or_in_bangla_too(self):
        recorder = self.solve_recorder()
        for question in ("How do I find the domain of f(x) = ln(5 - x)?", "৩ নং প্রশ্নের উত্তর কী?",
                         "4 no proshner uttor ki?"):
            answer = _done(self.ask_events(question, **self.reading(2, self.paper)))
            self.assertEqual(answer["answer_status"], Message.AnswerStatus.SOLUTION, question)
        self.assertEqual(len(recorder.calls), 3)

    def test_the_page_buttons_still_explain_the_page_itself(self):
        recorder = self.solve_recorder()
        answer = _done(self.ask_events("Explain this page", **self.reading(2, self.paper)))
        self.assertEqual(answer["answer_status"], "grounded")
        self.assertEqual({c["page_number"] for c in answer["citations"]}, {2})
        self.assertEqual(recorder.calls, [])

    def test_solve_all_in_the_reader_means_the_open_paper(self):
        # A newer paper in the course would win outside the reader (pick_document: newest paper).
        newer = Document(owner=self.owner, course=self.course, title="Physics question paper",
                         original_filename="physics.pdf", file_type="pdf", file_size=8,
                         status=Document.Status.READY, page_count=1)
        newer.file.save("physics.pdf", ContentFile(b"%PDF-1.4"), save=True)
        recorder = self.solve_recorder()
        answer = _done(self.ask_events("solve all the questions", **self.reading(1, self.paper)))
        self.assertEqual(answer["metadata"]["solve"]["document"], str(self.paper.id))
        self.assertEqual(len(recorder.calls), 1)

    def test_lecture_questions_are_not_sent_to_the_solver(self):
        recorder = self.solve_recorder()
        answer = _done(self.ask_events("What do ribosomes do?", **self.reading(2)))
        self.assertEqual(answer["answer_status"], "grounded")
        self.assertEqual(recorder.calls, [])


class PageVideosTests(ReaderHelpTestCase):
    def setUp(self):
        super().setUp()
        Concept.objects.filter(course=self.course).delete()  # the map built on upload: known concepts instead
        for order, (name, page) in enumerate((("Ribosomes", 2), ("Translation", 2), ("Transfer RNA", 2),
                                              ("Golgi apparatus", 3), ("Mitochondria", 1))):
            Concept.objects.create(course=self.course, name=name, key=name.lower(), source_document=self.book,
                                   source_page=page, order=order)

    def videos(self, **params):
        return self.api.get("/api/learner/videos/", {"course": str(self.course.id), **params})

    def test_a_page_request_searches_the_pages_topic_not_the_button_words(self):
        response = self.videos(q="Summarise this page.", document=str(self.book.id), page=2)
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["topic"], "Ribosomes")
        self.assertEqual(response.data["topics"][:3], ["Ribosomes", "Translation", "Transfer RNA"])
        self.assertNotIn("Golgi apparatus", response.data["topics"])
        self.assertNotIn("Summarise", response.data["query"])
        self.assertNotIn("Cell biology", response.data["query"])  # the course title says nothing about a page

    def test_a_question_with_its_own_topic_keeps_it_without_the_course_title(self):
        response = self.videos(q="videos on transfer RNA", document=str(self.book.id), page=2)
        self.assertIn("transfer RNA", response.data["topic"])
        self.assertNotIn("Cell biology", response.data["query"])
        self.assertTrue(response.data["topics"])

    def test_the_reported_query_without_the_reader_is_unchanged(self):
        response = self.videos(q="photosynthesis")
        self.assertEqual(response.status_code, 200)
        self.assertNotIn("topics", response.data)

    def test_the_page_must_be_readable_and_in_range(self):
        response = self.videos(q="Explain this page", document="00000000-0000-0000-0000-000000000000", page=1)
        self.assertEqual(response.status_code, 404)
        response = self.videos(q="Explain this page", document=str(self.book.id), page=99)
        self.assertEqual(response.status_code, 400)
        other = make_course(self.owner, code="BIO 102", title="Genetics")
        response = self.api.get("/api/learner/videos/", {"course": str(other.id), "q": "x",
                                                         "document": str(self.book.id), "page": 1})
        self.assertEqual(response.status_code, 400)
        stranger = client_for(self.stranger).get("/api/learner/videos/", {
            "course": str(self.course.id), "q": "x", "document": str(self.book.id), "page": 1})
        self.assertEqual(stranger.status_code, 404)

    def test_a_complaint_about_the_videos_in_the_reader_brings_the_pages_videos(self):
        for question in ("videos are wrong",
                         "you r suggesting wrong videos . vodeos should be about the topic of the current page"):
            answer = _done(self.ask_events(question, **self.reading(2)))
            self.assertEqual(answer["metadata"]["intent"], "videos", question)
            self.assertEqual(answer["metadata"]["videos"]["topic"], "Ribosomes", question)
            self.assertTrue(answer["content"].startswith("Sorry"), answer["content"])

    def test_asking_for_videos_for_this_page(self):
        for question in ("Suggest videos for this page", "ei page er video dao"):
            answer = _done(self.ask_events(question, **self.reading(3)))
            self.assertEqual(answer["metadata"]["videos"]["topic"], "Golgi apparatus", question)

    def test_a_page_topic_without_videos_hands_over_to_the_next_one(self):
        # Seen live: YouTube had nothing for the single Bangla word "বহুপদী" - the page's next topic has.
        video = {"id": "abcdefghijk", "title": "Translation explained", "url": "https://youtu.be/abcdefghijk"}
        fetch = mock.Mock(side_effect=lambda query, language: [] if query == "Ribosomes" else [video])
        with mock.patch("apps.learner.videos.fetch_candidates", fetch), \
                mock.patch("apps.learner.videos.rank", side_effect=lambda candidates, *a, **k: list(candidates)):
            response = self.videos(q="Summarise this page.", document=str(self.book.id), page=2)
        self.assertEqual([c.args[0] for c in fetch.call_args_list], ["Ribosomes", "Translation"])
        self.assertEqual((response.data["topic"], response.data["source"]), ("Translation", "youtube"))
        self.assertEqual(response.data["topics"][:2], ["Ribosomes", "Translation"])

    def test_a_topic_the_student_named_is_not_swapped(self):
        fetch = mock.Mock(return_value=[])
        with mock.patch("apps.learner.videos.fetch_candidates", fetch):
            response = self.videos(q="videos on transfer RNA", document=str(self.book.id), page=2)
        self.assertEqual(fetch.call_count, 1)
        self.assertEqual(response.data["source"], "search_link")

    def test_a_page_without_concepts_uses_the_document_title(self):
        Concept.objects.filter(course=self.course).delete()
        response = self.videos(q="Explain this page", document=str(self.book.id), page=4)
        self.assertEqual(response.data["topic"], "Cell organelles")


class StaleConceptMapTests(ReaderHelpTestCase):
    def test_a_map_older_than_its_material_is_built_again(self):
        built = timezone.now() - timezone.timedelta(days=2)
        ConceptMap.objects.update_or_create(course=self.course, defaults={
            "status": ConceptMap.Status.READY, "built_at": built})
        Document.objects.filter(pk=self.paper.pk).update(processed_at=timezone.now())
        with mock.patch("apps.api.views_learner.queue_concept_map") as queue:
            self.api.get("/api/learner/map/", {"course": str(self.course.id)})
        queue.assert_called_once_with(self.course.pk)

    def test_an_up_to_date_map_is_left_alone(self):
        ConceptMap.objects.update_or_create(course=self.course, defaults={
            "status": ConceptMap.Status.READY, "built_at": timezone.now() + timezone.timedelta(minutes=1)})
        with mock.patch("apps.api.views_learner.queue_concept_map") as queue:
            self.api.get("/api/learner/map/", {"course": str(self.course.id)})
        queue.assert_not_called()
