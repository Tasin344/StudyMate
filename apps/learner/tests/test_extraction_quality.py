"""Quality of the deterministic concept extractor (no language model).

The labelled check scores the course map built from the showcase material
and from a CSE 111 style proposal against hand-made gold sets
(``apps/learner/showcase/gold.py``); the unit tests pin the individual rules.
"""

from __future__ import annotations

from unittest import mock

from django.test import TestCase, override_settings

from apps.documents.models import Chunk, Document, DocumentPage
from apps.documents.services import chunk_document
from apps.learner import extraction
from apps.learner.extraction import HEURISTIC_VERSION, build_concept_map, heuristic_extract
from apps.learner.models import Concept, ConceptEdge, DocumentExtraction
from apps.learner.showcase import MATERIALS, extracted_pages, gold
from apps.learner.text import normalize_key, words

from .factories import make_course, make_document, make_user


def add_document(course, title, pages, *, file_type="pdf", key_terms=()):
    """A processed document whose pages and chunks come from the real chunker."""
    document = Document.objects.create(
        owner=course.owner, course=course, title=title, original_filename=f"{title}.{file_type}",
        file_type=file_type, status=Document.Status.READY, page_count=len(pages), key_terms=list(key_terms),
    )
    DocumentPage.objects.bulk_create([
        DocumentPage(document=document, page_number=number, text=text, char_count=len(text)) for number, text in pages
    ])
    Chunk.objects.bulk_create([
        Chunk(document=document, owner=course.owner, course=course, index=c.index, text=c.text,
              page_number=c.page_number, char_start=c.char_start, char_end=c.char_end)
        for c in chunk_document(pages)
    ])
    return document


def course_map(course):
    concepts = [(c.key, list(c.aliases or [])) for c in Concept.objects.filter(course=course)]
    edges = [(e.prerequisite.key, e.dependent.key)
             for e in ConceptEdge.objects.filter(course=course).select_related("prerequisite", "dependent")]
    return concepts, edges


@override_settings(LEARNER_LLM_EXTRACTION=False)
class ShowcaseMapQualityTests(TestCase):
    """BIO 101: the showcase decks (rendered to PDF and read back) and notes."""

    @classmethod
    def setUpTestData(cls):
        cls.user = make_user()
        cls.course = make_course(cls.user, code="BIO 101", title="Photosynthesis")
        for material in MATERIALS:
            add_document(cls.course, material.title, extracted_pages(material), file_type=material.file_type,
                         key_terms=["light", "energy", "cycle", "reactions", "which"])  # local-provider style
        cls.result = build_concept_map(cls.course)
        concepts, edges = course_map(cls.course)
        cls.score = gold.score(
            concepts, edges, required=gold.BIO_REQUIRED, acceptable=gold.BIO_ACCEPTABLE,
            required_edges=gold.BIO_REQUIRED_EDGES, acceptable_edges=gold.BIO_ACCEPTABLE_EDGES,
        )

    def test_concepts_are_the_ones_a_teacher_would_list(self):
        s = self.score
        self.assertGreaterEqual(s.concept_recall, 0.95, f"missing {s.missing}")
        self.assertGreaterEqual(s.concept_precision, 0.9, f"unexpected {s.wrong}")

    def test_prerequisites_follow_the_material(self):
        s = self.score
        self.assertGreaterEqual(s.edge_recall, 0.9, f"missing {s.missing_edges}")
        self.assertGreaterEqual(s.edge_precision, 0.85, f"unexpected {s.wrong_edges}")

    def test_the_chain_behind_the_demo_is_present(self):
        concepts, edges = course_map(self.course)
        self.assertIn(("light dependent reaction", "calvin cycle"), edges)
        light = Concept.objects.get(course=self.course, key="light dependent reaction")
        self.assertIn("light reaction", light.aliases)
        self.assertTrue(light.description.startswith("The light-dependent reactions"))
        self.assertEqual(light.source_page, 1)

    def test_local_provider_key_terms_do_not_become_concepts(self):
        keys = {key for key, _ in course_map(self.course)[0]}
        self.assertFalse({"light", "energy", "cycle", "reaction", "which"} & keys)


@override_settings(LEARNER_LLM_EXTRACTION=False)
class ProposalMapQualityTests(TestCase):
    """A CSE 111 style proposal plus the course's two junk uploads."""

    @classmethod
    def setUpTestData(cls):
        user = make_user()
        cls.course = make_course(user, code="CSE 111", title="SDP")
        add_document(cls.course, "SDP Proposal", gold.CSE_PAGES)
        for title, text, key_terms in gold.CSE_EXTRA_DOCUMENTS:
            add_document(cls.course, title, [(1, text)], file_type="txt", key_terms=key_terms)
        build_concept_map(cls.course)
        concepts, edges = course_map(cls.course)
        cls.score = gold.score(concepts, edges, required=gold.CSE_REQUIRED, acceptable=gold.CSE_ACCEPTABLE,
                               junk=gold.CSE_JUNK)
        cls.concepts, cls.edges = concepts, edges

    def test_no_junk_concepts(self):
        self.assertEqual(self.score.junk, [])

    def test_precision_and_recall(self):
        s = self.score
        self.assertGreaterEqual(s.concept_recall, 0.85, f"missing {s.missing}")
        self.assertGreaterEqual(s.concept_precision, 0.8, f"unexpected {s.wrong}")

    def test_abbreviation_and_broken_hyphen_long_form_merge(self):
        rag = Concept.objects.get(course=self.course, key="rag")
        self.assertIn("retrieval augmented generation", rag.aliases)
        llm = Concept.objects.get(course=self.course, key="llm")
        self.assertIn("large language model", llm.aliases)

    def test_edges_only_join_real_concepts(self):
        keys = {key for key, _ in self.concepts}
        junk_edges = [edge for edge in self.edges if set(edge) & gold.CSE_JUNK]
        self.assertEqual(junk_edges, [])
        self.assertTrue(all(a in keys and b in keys for a, b in self.edges))


def extract(text, *, key_terms=(), page=1):
    user = make_user(f"u{abs(hash(text)) % 10**8}")
    course = make_course(user, code=f"T{abs(hash(text)) % 10**6}")
    document = add_document(course, "Doc", [(page, text)], key_terms=key_terms)
    return {c["key"]: c for c in heuristic_extract(document)["concepts"]}, course


@override_settings(LEARNER_LLM_EXTRACTION=False)
class CandidateRuleTests(TestCase):
    def test_verb_phrases_and_fragments_are_not_concepts(self):
        text = (
            "The AI tutor answers questions. The AI tutor answers questions quickly. The tutor answers questions. "
            "Results are shown separately. Results are shown separately. Results are shown separately. "
            "Students generate summaries. Students generate summaries. Students generate summaries. "
            "Labelled external sources appear. Labelled external sources appear. Labelled external sources appear. "
            "It makes quizzes, flashcards and notes. It makes quizzes, flashcards and notes. "
            "It makes quizzes, flashcards and notes."
        )
        keys, _ = extract(text)
        for junk in ("answers question", "shown separately", "generate summary", "labelled external source",
                     "quizzes flashcard", "quiz flashcard"):
            self.assertNotIn(junk, keys)

    def test_generic_and_file_type_words_are_dropped_even_as_key_terms(self):
        keys, _ = extract("Test content for upload. Upload a TXT file. The TXT test is content. TXT TXT TXT.",
                          key_terms=["Content", "Test", "Upload", "TXT"])
        self.assertFalse({"content", "test", "upload", "txt"} & set(keys))

    def test_model_written_key_terms_are_preferred(self):
        text = ("Gradient descent updates the weights step by step. The learning rate sets the step size. "
                "Gradient descent stops when the loss is flat.")
        keys, _ = extract(text, key_terms=["Gradient descent", "Learning rate"])
        self.assertIn("gradient descent", keys)
        self.assertIn("learning rate", keys)

    def test_defined_terms_called_terms_and_headings(self):
        text = (
            "Binary search trees\n"
            "A binary search tree is a tree in which every left child is smaller than its parent.\n"
            "Rotations keep a binary search tree balanced. A tree whose heights differ by at most one is "
            "called an AVL tree. An AVL tree rotates after inserts."
        )
        keys, _ = extract(text)
        self.assertIn("binary search tree", keys)
        self.assertIn("avl tree", keys)
        self.assertTrue(keys["binary search tree"]["defined"])
        self.assertIn("is a tree", keys["binary search tree"]["definition"])

    def test_possessives_and_hyphens(self):
        self.assertEqual(normalize_key("The student\u2019s notes"), "student note")
        self.assertEqual(normalize_key("light-dependent reactions"), normalize_key("light dependent reactions"))
        tokens = words("সালোকসংশ্লেষণ হলো প্রক্রিয়া")  # vowel signs must not split Bengali words
        self.assertEqual(len(tokens), 3)
        self.assertGreaterEqual(len(tokens[0]), 10)

    def test_bengali_handout_terms_join_the_english_concepts(self):
        text = ("ক্যালভিন চক্র (Calvin cycle) স্ট্রোমায় ঘটে। রুবিসকো (RuBisCO) এনজাইম কার্বন সংবন্ধন "
                "(carbon fixation) ঘটায়। ক্যালভিন চক্র ATP ব্যবহার করে।")
        keys, _ = extract(text, key_terms=["ক্যালভিন", "চক্র"])
        self.assertIn("calvin cycle", keys)
        self.assertIn("carbon fixation", keys)
        self.assertNotIn("ক্যালভিন", keys)


@override_settings(LEARNER_LLM_EXTRACTION=False)
class EdgeEvidenceTests(TestCase):
    def build(self, text, key_terms):
        user = make_user()
        course = make_course(user)
        add_document(course, "Doc", [(1, text)], key_terms=key_terms)
        build_concept_map(course)
        return set(course_map(course)[1])

    def test_a_cue_with_other_words_in_between_is_not_evidence(self):
        edges = self.build(
            "Students upload course notes and use a RAG pipeline. The RAG pipeline answers from the notes. "
            "Course notes are files. The RAG pipeline is a retriever plus a generator.",
            ["RAG pipeline", "Course notes"],
        )
        self.assertNotIn(("rag pipeline", "course note"), edges)

    def test_co_occurrence_alone_is_not_a_prerequisite(self):
        edges = self.build(
            "Stacks and queues are both lists. Stacks and queues hold items. Stacks and queues are taught together.",
            ["Stacks", "Queues"],
        )
        self.assertEqual(edges, set())

    def test_cue_lists_on_both_sides(self):
        edges = self.build(
            "ATP and NADPH are the inputs of the Calvin cycle. The Calvin cycle makes sugar.",
            ["ATP", "NADPH", "Calvin cycle"],
        )
        self.assertIn(("atp", "calvin cycle"), edges)
        self.assertIn(("nadph", "calvin cycle"), edges)

    def test_definition_order_needs_a_real_definition(self):
        edges = self.build(
            "Recursion is a function calling itself. A base case is the input where recursion stops. "
            "Memoization appears with recursion in many examples. Memoization appears with recursion again.",
            ["Recursion", "Base case", "Memoization"],
        )
        self.assertIn(("recursion", "base case"), edges)
        self.assertNotIn(("recursion", "memoization"), edges)


@override_settings(LEARNER_LLM_EXTRACTION=False)
class HeuristicCacheTests(TestCase):
    def test_an_old_heuristic_cache_is_recomputed_without_asking_the_model(self):
        user = make_user()
        course = make_course(user)
        document = make_document(course)
        DocumentExtraction.objects.create(document=document, method="heuristic", payload={
            "processed_at": "", "method": "heuristic", "edges": [],
            "concepts": [{"name": "content", "key": "content", "aliases": [], "score": 9, "position": 0}],
        })
        with mock.patch.object(extraction, "_llm_available") as llm:
            build_concept_map(course)
        llm.assert_not_called()
        cached = DocumentExtraction.objects.get(document=document)
        self.assertEqual(cached.payload["version"], HEURISTIC_VERSION)
        self.assertNotIn("content", {c.key for c in Concept.objects.filter(course=course)})

    def test_rebuild_keeps_practised_concepts_whose_key_changed(self):
        from apps.learner.models import MasteryEvent

        user = make_user()
        course = make_course(user)
        make_document(course)
        build_concept_map(course)
        light = Concept.objects.get(course=course, key="light reaction")
        Concept.objects.filter(pk=light.pk).update(key="light-reaction")  # a key from the old normaliser
        MasteryEvent.objects.create(user=user, concept=light, course=course, source="quiz", score=0)
        build_concept_map(course)
        light.refresh_from_db()
        self.assertEqual(light.key, "light reaction")
        self.assertEqual(Concept.objects.filter(course=course, name__iexact=light.name).count(), 1)

    def test_practised_junk_from_an_older_extractor_is_removed(self):
        from apps.learner.models import MasteryEvent

        user = make_user()
        course = make_course(user)
        make_document(course)
        build_concept_map(course)
        junk = Concept.objects.create(course=course, name="content")
        kept = Concept.objects.create(course=course, name="Ribosome")
        for concept in (junk, kept):
            MasteryEvent.objects.create(user=user, concept=concept, course=course, source="quiz", score=0)
        build_concept_map(course)
        self.assertFalse(Concept.objects.filter(pk=junk.pk).exists())
        self.assertTrue(Concept.objects.filter(pk=kept.pk).exists())

    def test_abbreviation_long_forms_stay_inside_their_clause(self):
        keys, _ = extract(
            "The mapping uses the Knowledge Profile (WK), Complex Engineering Problems (WP) and more. "
            "Mapping with Knowledge Profile (WK). Software development life cycle (SDLC) is iterative.")
        self.assertNotIn("wk", keys)
        self.assertNotIn("wp", keys)
        self.assertIn("software development life cycle", keys["sdlc"]["aliases"])
