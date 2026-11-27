"""Requests the live tutor QA run (2026-11-24) sent to the web although the material answers them.

"What topics are covered in this course?" and "এই কোর্সের মূল বিষয়গুলো কী?" (the whole course),
"What does page 5 of the LDA slides say?" (one page), "MCQ গুলোর উত্তর দাও" (solve the paper),
and "How does BFS work?" - the BFS lecture transcript says "breath for search"; only its title says
"BFS", so "Proof of Work" in a blockchain lecture was the best match.
"""

from types import SimpleNamespace

from django.test import SimpleTestCase

from apps.ai_engine.bm25 import BM25Index, searchable_title, titled_overlap
from apps.ai_engine.intents import OVERVIEW, QUESTION, SOLVE, classify_intent, page_numbers
from apps.ai_engine.prompts import build_tutor_prompt
from apps.ai_engine.rag import RAGService, strip_question_frame


class RequestKindTests(SimpleTestCase):
    def test_the_whole_course(self):
        for question in ("What topics are covered in this course?", "এই কোর্সের মূল বিষয়গুলো কী?",
                         "What did we learn in this course?", "এই কোর্সে কী কী পড়ানো হয়?", "show me the syllabus",
                         "What does this course cover?"):
            with self.subTest(question=question):
                intent = classify_intent(question)
                self.assertEqual((intent.kind, intent.topic), (OVERVIEW, []))

    def test_a_page(self):
        for question, topic, pages in (
            ("What does page 5 of the LDA slides say?", ["lda"], [5]),
            ("LDA স্লাইডের ৫ নং পৃষ্ঠায় কী আছে?", ["lda"], [5]),
            ("explain slide 3", [], [3]),
            ("summarize pages 2 and page 3 of the proposal", ["proposal"], [2, 3]),
        ):
            with self.subTest(question=question):
                intent = classify_intent(question)
                self.assertEqual(intent.kind, OVERVIEW)
                self.assertEqual(intent.topic, topic)
                self.assertTrue(set(pages) <= set(intent.pages))

    def test_a_question_that_only_mentions_a_page_is_still_a_question(self):
        for question in ("What is ATP according to page 4?", "What is the p value?", "How many pages does a thesis need?"):
            with self.subTest(question=question):
                self.assertEqual(classify_intent(question).kind, QUESTION)

    def test_page_numbers(self):
        self.assertEqual(page_numbers("page 5 and slide 7"), [5, 7])
        self.assertEqual(page_numbers("৫ নং পৃষ্ঠা"), [5])
        self.assertEqual(page_numbers("pg 12"), [12])

    def test_bangla_and_banglish_mcq_requests_solve_the_paper(self):
        for question in ("MCQ গুলোর উত্তর দাও", "mcq gulor uttor dao", "সৃজনশীল প্রশ্নের উত্তর দাও"):
            with self.subTest(question=question):
                self.assertEqual(classify_intent(question).kind, SOLVE)
        self.assertNotEqual(classify_intent("MCQ কী?").kind, SOLVE)


class TitleSearchTests(SimpleTestCase):
    CHUNKS = [
        {"document_id": "bfs", "document_title": "Graph traversal: BFS and DFS (lecture video)", "index": 0,
         "page_number": 2, "text": "hi the topic is breath for search: we visit the vertices level by level with a queue"},
        {"document_id": "chain", "document_title": "01-Introduction to Blockchains.pdf", "index": 0,
         "page_number": 31, "text": "Proof of Work. Objective: ensure that some amount of work has been invested"},
    ]

    def test_a_topic_named_only_in_the_title_is_found(self):
        hits = BM25Index(chunks=self.CHUNKS).search("How does BFS work?", top_k=2)
        self.assertEqual(hits[0].document_id, "bfs")

    def test_the_question_frame_is_no_search_term(self):
        self.assertEqual(strip_question_frame("How does BFS work?"), "How does BFS")
        self.assertEqual(strip_question_frame("explain how proof of work works"), "explain how proof of work")
        self.assertEqual(strip_question_frame("What is proof of work?"), "What is proof of work?")
        self.assertEqual(strip_question_frame("How do I get work done?"), "How do I get work done?")

    def test_a_passage_that_says_it_itself_ranks_above_one_with_only_the_title(self):
        # Live QA run: with titles at full weight every passage of the revision notes tied and
        # the one about a cold sunny day fell out of the top six.
        question = "In the revision notes, what limits photosynthesis on a cold sunny day?"
        title = "Revision notes - Limiting factors"
        specific = titled_overlap(question, title, "On a cold sunny day temperature limits photosynthesis.")
        general = titled_overlap(question, title, "A limiting factor is the condition in shortest supply.")
        self.assertGreater(specific, general)
        self.assertGreater(titled_overlap("How does BFS work?", "Graph traversal: BFS and DFS", "breath for search"), 0.15)

    def test_file_extensions_are_not_searched(self):
        self.assertEqual(searchable_title("6. LDA.pdf"), "6. LDA")


class OverviewPassageTests(SimpleTestCase):
    def store(self, chunks):
        return SimpleNamespace(chunks_in_scope=lambda **kw: chunks)

    @staticmethod
    def chunk(document, title, page, index):
        return SimpleNamespace(document_id=document, document_title=title, page_number=page,
                               metadata={"chunk_index": index}, text=f"{title} p{page}")

    def test_a_page_request_reads_that_page_of_the_named_document(self):
        chunks = [self.chunk("lda", "6. LDA.pdf", page, page) for page in range(1, 11)]
        chunks += [self.chunk("rag", "RAG Lecture Notes", 5, 0)]
        service = RAGService(client=SimpleNamespace(use_fallback=True), store=self.store(chunks))
        picked = service._overview_chunks(classify_intent("What does page 5 of the LDA slides say?"),
                                          user_id="u", course_id="c", document_ids=None, top_k=6)
        self.assertEqual([(c.document_id, c.page_number) for c in picked], [("lda", 5)])

    def test_an_overview_of_a_course_without_material_says_so(self):
        service = RAGService(client=SimpleNamespace(use_fallback=True), store=self.store([]))
        result = service.search("summarize my notes", user_id="u", course_id="c")
        self.assertEqual(result.small_talk.flavour, "no_material")

    def test_the_course_overview_reads_every_document(self):
        chunks = [self.chunk(doc, title, page, page) for doc, title in (("a", "Lecture 1"), ("b", "Lecture 2"))
                  for page in range(1, 6)]
        service = RAGService(client=SimpleNamespace(use_fallback=True), store=self.store(chunks))
        picked = service._overview_chunks(classify_intent("What topics are covered in this course?"),
                                          user_id="u", course_id="c", document_ids=None, top_k=6)
        self.assertEqual({c.document_id for c in picked}, {"a", "b"})


class OverviewPromptTests(SimpleTestCase):
    def test_the_model_is_told_what_an_overview_wants_outside_the_question(self):
        from apps.ai_engine.gemini_client import _QUESTION_TERMINATORS, _extract_section

        contexts = [{"text": "Blockchains", "document_title": "Lecture", "page_label": "Page", "page_number": 1}]
        for overview, words in (("overview", "main topics"), ("pages:5", "page 5")):
            with self.subTest(overview=overview):
                prompt = build_tutor_prompt("give me an overview of the blockchain lecture", contexts, overview=overview)
                self.assertIn(words, prompt)
                question = _extract_section(prompt, "STUDENT QUESTION:", _QUESTION_TERMINATORS)
                self.assertEqual(question.strip(), "give me an overview of the blockchain lecture")
        self.assertNotIn("main topics", build_tutor_prompt("what is a block?", contexts))
