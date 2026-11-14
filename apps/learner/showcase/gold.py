"""Labelled check of the deterministic concept extractor.

Two small hand-labelled cases:

* ``BIO``: the showcase course (``apps/learner/showcase/materials``), run
  through the real PDF/TXT extractors.  Gold: the concepts a biology teacher
  would put on the map, the ones that are acceptable but not required, and
  the prerequisite pairs the material states.
* ``CSE``: a project-proposal style document written like the CSE 111 course
  on the development database (PDF text with broken hyphens such as
  ``Retrieval -Augmented``, curly possessives, objective lists, a feature
  table) plus the two tiny junk uploads that course has.  Gold: concepts that
  are fine, concepts that are required, and junk that must never appear.

``score`` turns an extracted map into precision/recall numbers; the tests in
``apps/learner/tests/test_extraction_quality.py`` hold them to thresholds and
``manage.py check_concept_extraction`` prints them for the evaluation chapter.
"""

from __future__ import annotations

from dataclasses import dataclass, field

# ---------------------------------------------------------------------------
# BIO 101 (showcase)
# ---------------------------------------------------------------------------
BIO_REQUIRED = frozenset({
    "photosynthesis", "light energy", "pigment", "chlorophyll", "carotenoid", "chloroplast", "thylakoid",
    "stroma", "light dependent reaction", "photosystem", "photolysis", "electron transport chain", "atp",
    "nadph", "calvin cycle", "carbon fixation", "rubisco", "rubp", "g3p", "glucose", "limiting factor",
    "light intensity", "carbon dioxide concentration", "temperature",
})
BIO_ACCEPTABLE = BIO_REQUIRED | frozenset({
    "carbon dioxide", "oxygen", "water", "photon", "wavelength", "visible light", "excited state", "granum",
    "thylakoid membrane", "photosystem i", "photosystem ii", "reaction centre", "proton gradient",
    "atp synthase", "reducing power", "nadp", "light independent reaction", "reduction phase",
    "regeneration phase", "3 phosphoglycerate", "starch", "cellular respiration", "enzyme", "rate of photosynthesis",
    "electron carrier", "accessory pigment", "chemical energy", "energy currency", "rate graph",
    "glyceraldehyde 3 phosphate", "ribulose bisphosphate", "adenosine triphosphate", "light reaction",
    "electron", "organelle", "sugar",
})
# (prerequisite, dependent) pairs the material states; "required" ones must be found.
BIO_REQUIRED_EDGES = frozenset({
    ("light energy", "chlorophyll"),
    ("chlorophyll", "light dependent reaction"),
    ("light energy", "light dependent reaction"),
    ("light dependent reaction", "calvin cycle"),
    ("atp", "calvin cycle"),
    ("nadph", "calvin cycle"),
    ("calvin cycle", "glucose"),
    ("carbon fixation", "calvin cycle"),
    ("rubisco", "carbon fixation"),
    ("light dependent reaction", "limiting factor"),
    ("calvin cycle", "limiting factor"),
})
BIO_ACCEPTABLE_EDGES = BIO_REQUIRED_EDGES | frozenset({
    ("pigment", "chlorophyll"), ("pigment", "carotenoid"), ("chlorophyll", "carotenoid"),
    ("light dependent reaction", "photosynthesis"), ("calvin cycle", "photosynthesis"),
    ("photosynthesis", "chloroplast"), ("chloroplast", "thylakoid"), ("chlorophyll", "thylakoid"),
    ("thylakoid", "stroma"), ("pigment", "thylakoid"),
    ("chlorophyll", "photosystem"), ("carotenoid", "photosystem"), ("light energy", "photosystem"),
    ("photosystem ii", "photolysis"), ("photosystem", "photolysis"), ("photosystem", "electron transport chain"), ("water", "photolysis"),
    ("oxygen", "photolysis"), ("photosystem ii", "electron transport chain"),
    ("photosystem i", "electron transport chain"), ("thylakoid membrane", "electron transport chain"),
    ("thylakoid", "electron transport chain"), ("proton gradient", "atp synthase"), ("atp", "atp synthase"),
    ("electron transport chain", "atp synthase"), ("electron transport chain", "proton gradient"),
    ("carbon dioxide", "carbon fixation"), ("carbon dioxide", "rubp"), ("rubp", "carbon fixation"),
    ("calvin cycle", "g3p"), ("g3p", "glucose"), ("atp", "g3p"), ("nadph", "g3p"),
    ("carbon fixation", "rubisco"), ("calvin cycle", "rubisco"),
    ("photosynthesis", "limiting factor"), ("light energy", "light intensity"),
    ("limiting factor", "light intensity"), ("carbon dioxide", "carbon dioxide concentration"),
    ("limiting factor", "carbon dioxide concentration"), ("limiting factor", "temperature"),
    ("light dependent reaction", "light intensity"), ("carbon fixation", "carbon dioxide concentration"),
    ("rubisco", "temperature"), ("light energy", "photosynthesis"), ("glucose", "photosynthesis"),
    ("chlorophyll", "light energy"), ("light energy", "excited state"), ("chlorophyll", "excited state"),
    ("thylakoid", "granum"), ("electron carrier", "nadph"), ("light dependent reaction", "atp"),
    ("light dependent reaction", "nadph"), ("light dependent reaction", "oxygen"),
    ("photosynthesis", "light dependent reaction"), ("photosynthesis", "calvin cycle"),
    ("light dependent reaction", "photolysis"), ("photolysis", "light dependent reaction"),
    ("photosystem", "light dependent reaction"), ("electron transport chain", "light dependent reaction"),
    ("light energy", "chloroplast"), ("glucose", "starch"), ("glucose", "cellular respiration"),
    ("stroma", "calvin cycle"), ("thylakoid", "light dependent reaction"),
    ("light energy", "photon"), ("photon", "light energy"), ("wavelength", "light energy"),
    ("nadph", "reducing power"), ("enzyme", "rubisco"), ("enzyme", "atp synthase"),
})

# ---------------------------------------------------------------------------
# CSE 111 style project proposal (PDF text with its usual artifacts)
# ---------------------------------------------------------------------------
CSE_PAGES = [
    (1, """Bangladesh University of Business and Technology
Department of Computer Science and Engineering

CSE 400: Software Development IV

Project Proposal

Title: StudyMate AI: A Retrieval-Augmented Generative AI System for Course-Specific
Student Learning

Submitted By
Full ID Full Name Intake/Section
A. Rahman 20230000001 52/5
B. Akter 20230000002 52/5"""),
    (2, """Page 2 of 8

1. Problem Statement
University students collect large amounts of course material, such as lecture
slides, PDF notes and previous question papers, spread across devices. Keyword
search can find a word but cannot explain a concept or test a student’s
understanding. General -purpose large language model (LLM) assistants can answer
academic questions, but their answers are not tied to the student’s own course
content and may contain fluent but wrong statements, known as hallucinations.
Retrieval -Augmented Generation (RAG) addresses this gap by retrieving relevant
passages from a trusted document collection and supplying them to the LLM as
context, so answers become grounded and traceable. StudyMate AI is a web -based
platform in which students upload their course materials and use a RAG pipeline to
ask questions with source citations, generate summaries, quizzes, flashcards, and
viva questions, and practice weak topics.

2. Objectives
a. To develop a secure web -based platform with course -wise organization for
uploading study materials in PDF, DOCX, PPTX, and TXT formats.
b. To implement a custom RAG pipeline consisting of text extraction, chunking,
embedding generation, and vector similarity search.
c. To build an AI tutor that answers questions using the retrieved material, shows
page- or slide -level source citations, and offers a web search whose results
are shown separately as labelled external sources.
d. To generate summaries, multiple -choice quizzes, flashcards, viva questions, and
written -answer feedback from uploaded material.
e. To defend against prompt injection and protect API keys."""),
    (3, """Page 3 of 8

3. Methodology
• System Design: Designing the layered architecture, the relational schema, the
REST API and prompt templates for tutoring and quiz generation.
• Core Development: Uploaded files are processed in the background: text is
extracted page by page, split into overlapping chunks, and embedded with an
embedding model. The embeddings are saved in a vector database.
• AI Module Development: Building retrieval with cosine similarity search and
grounded prompting following the RAG approach. A similarity threshold triggers a
“not found in your material” response, after which the student may request a web
search whose results are shown separately as labelled external sources.
• Integration: Connecting chat history, quiz scoring, the progress dashboard, and the
Django admin panel. In the course workspace the student can ask the AI tutor questions.
• Testing and Evaluation: Experiments compare RAG with a plain LLM baseline and
vary chunk size, top -k, and the similarity threshold. The similarity threshold is
tuned on 50 questions.

Prompt injection is an attack in which instructions hidden in an uploaded document
try to change the behaviour of the LLM. The tutor treats uploaded text as data.
Chunking is the step that splits the extracted text into overlapping fragments so that
retrieval can return small passages. Cosine similarity is a measure of how close two
embeddings are."""),
    (4, """Page 8 of 8

No. Feature Description
6 AI tutor (RAG) Answers questions using only the student’s selected course material.
7 Source citations Shows the file name and page or slide number for every answer.
9 Not-found handling Reports “not found in your material” when retrieval confidence is low.
10 Web search fallback Optional web search with clearly labelled external sources.
14 MCQ quiz generation Creates multiple-choice quizzes with answers and explanations.
17 Progress dashboard Shows activity, quiz scores, and weak topics with charts.
19 Practice weak topics Generates quizzes from the topics where the student scored low.
20 Written answer feedback Evaluates a typed answer against the material."""),
]
CSE_EXTRA_DOCUMENTS = [
    # (title, text, key_terms) - the junk uploads the CSE 111 course really has.
    ("Test Doc", "Test content for upload", ["content", "test", "upload"]),
    ("sdppp", "ollama launch claude --model minimax-m3.1-flash:cloud", ["claude", "cloud", "flash", "launch", "minimax-"]),
]
CSE_REQUIRED = frozenset({
    "rag", "llm", "prompt injection", "similarity threshold", "cosine similarity", "chunking", "source citation",
    "ai tutor", "web search",
})
CSE_ACCEPTABLE = CSE_REQUIRED | frozenset({
    "studymate ai", "ai", "rag pipeline", "custom rag pipeline", "similarity search", "vector similarity search",
    "vector database", "embedding", "embedding model", "hallucination", "api", "rest api", "rest", "quiz generation",
    "progress dashboard", "viva question", "practice weak topic", "weak topic", "quiz scoring", "chunk size",
    "django admin", "django admin panel", "plain llm", "plain llm baseline", "mcq quiz generation",
    "web search fallback", "not found handling", "overlapping fragment", "overlapping chunk", "chat history",
    "text extraction", "embedding generation", "grounded prompting", "keyword search", "api key", "top k",
    "rag approach", "study material", "course material", "relational schema", "layered architecture",
    "prompt template", "retrieval", "flashcard", "quiz", "summary", "chunk", "large language model",
    "retrieval augmented generation", "web based platform", "document collection", "core development",
    "ai module development", "system design", "retrieval confidence", "source", "mcq",
})
CSE_JUNK = frozenset({
    "content", "test", "upload", "txt", "pdf", "student", "student s", "shown separately", "answers question",
    "answer question", "written answer", "labelled external source", "generate summary", "quizzes flashcard",
    "quiz flashcard", "manages users document", "claude", "cloud", "flash", "launch", "minimax",
    "written answer feedback", "external source", "page", "submitted by", "full id", "problem statement",
    "objective", "methodology", "title", "intake section", "bangladesh university", "department",
})


@dataclass
class Score:
    concepts: int = 0
    edges: int = 0
    concept_precision: float = 0.0
    concept_recall: float = 0.0
    edge_precision: float = 0.0
    edge_recall: float = 0.0
    junk: list = field(default_factory=list)
    missing: list = field(default_factory=list)
    wrong: list = field(default_factory=list)
    wrong_edges: list = field(default_factory=list)
    missing_edges: list = field(default_factory=list)


def _keys(concept) -> set[str]:
    return {concept[0], *concept[1]}


def score(concepts: list[tuple[str, list[str]]], edges: list[tuple[str, str]], *, required, acceptable,
          required_edges=frozenset(), acceptable_edges=frozenset(), junk=frozenset()) -> Score:
    """Precision/recall of a map: ``concepts`` = ``[(key, aliases)]``, ``edges`` = ``[(prerequisite, dependent)]``.

    A concept counts as correct when its key or one of its aliases is acceptable;
    an edge when some key/alias pair of its two ends is an acceptable pair.
    """
    names = {key: _keys((key, aliases)) for key, aliases in concepts}
    correct = [key for key, keys in names.items() if keys & acceptable]
    found = set().union(*names.values()) if names else set()
    result = Score(concepts=len(concepts), edges=len(edges))
    result.concept_precision = round(len(correct) / len(concepts), 3) if concepts else 0.0
    result.concept_recall = round(len(required & found) / len(required), 3) if required else 1.0
    result.missing = sorted(required - found)
    result.wrong = sorted(key for key in names if key not in correct)
    result.junk = sorted(key for key, keys in names.items() if keys & junk)

    def pairs(a, b):
        return {(x, y) for x in names.get(a, {a}) for y in names.get(b, {b})}

    good_edges = [edge for edge in edges if pairs(*edge) & acceptable_edges]
    result.edge_precision = round(len(good_edges) / len(edges), 3) if edges else 0.0
    stated = set()
    for edge in edges:
        stated |= pairs(*edge)
    result.edge_recall = round(len(required_edges & stated) / len(required_edges), 3) if required_edges else 1.0
    result.missing_edges = sorted(required_edges - stated)
    result.wrong_edges = sorted(edge for edge in edges if edge not in good_edges)
    return result
