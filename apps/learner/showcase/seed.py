"""Seeding the showcase course and its student (``manage.py seed_showcase``).

Everything goes through the code paths a real student uses: the documents are
uploaded files processed by ``enqueue_processing`` (text extraction, chunking,
embeddings, summary), the concept map is built by ``build_concept_map``, quiz
attempts are graded by ``grade_answers`` and recorded by the learner model's
``quiz_feedback``, flashcard reviews go through ``record_review`` and the tutor
chats are asked through the tutor API in-process.  Only the clock is moved:
the history is spread over the last ten days, then the mastery log is
replayed in time order.

The story the history tells: the light chapter went well, the light-dependent
reactions did not (one of three right, flashcards forgotten, a hint asked
for), the Calvin-cycle quiz then failed on its three questions about the
cycle, and the Calvin-cycle flashcards reviewed the day before went well, so
the cycle is "learning" again (about 55%).  The root-cause card, the map
colours and "Focus next" all point at the light-dependent reactions from the
first click, and failing the demo quiz live (``DEMO_ANSWERS``) drops the
Calvin cycle to "weak" and blames the light reactions again.
"""

from __future__ import annotations

import logging
from io import StringIO
from dataclasses import dataclass, field
from datetime import timedelta

from django.core.files.base import ContentFile
from django.core.management import call_command
from django.db import transaction
from django.test.utils import override_settings
from django.utils import timezone

from apps.ai_engine.vector_store import VectorStore
from apps.courses.models import Course
from apps.documents.models import Document
from apps.documents.queue import enqueue_processing

from . import COURSE_CODE, COURSE_DESCRIPTION, COURSE_TITLE, MATERIALS, material_bytes

logger = logging.getLogger("studymate.learner")

#: Quiz -> questions: (text, options with the correct one FIRST, topic, explanation).
#: The options are rotated when stored so the right answer is not always "A".
#: Questions are linked to concepts by topic and by the concept names in the
#: stem, answer and explanation, so the Calvin-cycle questions the student
#: fails name no other concept: the link to the light reactions must come
#: from the concept map, which is what the demo shows.
QUIZZES = {
    "Lecture 1 quiz - Light and pigments": [
        ("What does light energy consist of?", ["Photons", "Electrons", "Protons", "Neutrons"], "Light energy",
         "Light energy is the energy carried by photons of sunlight."),
        ("Which photons carry more light energy?", ["Those with shorter wavelengths", "Those with longer "
         "wavelengths", "All photons carry the same energy", "Only green photons"], "Light energy",
         "A photon with a shorter wavelength carries more energy."),
        ("Why do most leaves look green?", ["Chlorophyll reflects green light", "Chlorophyll absorbs green light",
         "Leaves contain no pigments", "Green light carries the most energy"], "Chlorophyll",
         "Chlorophyll absorbs red and blue light and reflects green light."),
        ("Which colours of light does chlorophyll absorb most strongly?", ["Red and blue", "Green and yellow",
         "Only green", "Infrared only"], "Chlorophyll", "Chlorophyll absorbs red and blue light strongly."),
        ("What is a pigment?", ["A molecule that absorbs some wavelengths of light and reflects others",
         "An enzyme that fixes carbon dioxide", "A membrane sac inside the chloroplast",
         "A sugar made in the stroma"], "Pigment", "A pigment absorbs some wavelengths and reflects others."),
        ("What do carotenoids do?", ["Absorb extra light and pass the energy on", "Split water",
         "Make glucose", "Store starch"], "Carotenoids",
         "Carotenoids are accessory pigments that pass absorbed energy on."),
        ("Where does photosynthesis take place?", ["In the chloroplast", "In the nucleus", "In the mitochondria",
         "In the cell wall"], "Chloroplast", "The chloroplast is the organelle in which photosynthesis takes place."),
        ("What are thylakoids?", ["Flattened membrane sacs inside the chloroplast", "The fluid around the "
         "chloroplast", "Pores in the leaf surface", "Sugar molecules"], "Thylakoids",
         "Thylakoids are the flattened membrane sacs that hold the pigments."),
    ],
    "Lecture 2 quiz - The light-dependent reactions": [
        ("Where do the light-dependent reactions take place?", ["In the thylakoid membranes", "In the stroma",
         "In the cytoplasm", "In the cell wall"], "Light-dependent reactions",
         "They take place in the thylakoid membranes of the chloroplast."),
        ("What do the light-dependent reactions release as a by-product?", ["Oxygen", "Carbon dioxide",
         "Glucose", "Nitrogen"], "Light-dependent reactions",
         "Splitting water in the light-dependent reactions releases oxygen."),
        ("What do the light-dependent reactions need to run?", ["Chlorophyll and light energy",
         "Glucose and RuBisCO", "Carbon dioxide and G3P", "Starch and oxygen"], "Light-dependent reactions",
         "The light-dependent reactions require chlorophyll and light energy."),
        ("What is photolysis?", ["The splitting of water by photosystem II", "The fixing of carbon dioxide",
         "The making of glucose", "The breakdown of starch"], "Photolysis",
         "Photolysis splits water, replaces the lost electrons and releases oxygen."),
        ("What is ATP?", ["The energy currency of the cell", "A green pigment", "An enzyme that fixes carbon",
         "A five-carbon sugar"], "ATP", "Adenosine triphosphate (ATP) is the energy currency of the cell."),
        ("What does NADPH carry?", ["High-energy electrons (reducing power)", "Carbon dioxide", "Oxygen",
         "Water"], "NADPH", "NADPH is an electron carrier that delivers reducing power."),
    ],
    "Lecture 3 quiz - The Calvin cycle": [
        ("Why does the Calvin cycle stop soon after the light is switched off?", ["Its supply of energy carriers "
         "from the light-driven first stage runs out", "Darkness destroys its enzymes",
         "The leaf stops taking in air", "It only runs in the dark"], "Calvin cycle",
         "The Calvin cycle needs a steady supply of energy carriers that only the light-driven first stage makes."),
        ("How many turns of the Calvin cycle make one six-carbon sugar molecule?", ["Six", "One", "Two",
         "Three"], "Calvin cycle", "Each turn fixes one carbon atom, so six turns are needed."),
        ("Why is the Calvin cycle called a cycle?", ["Its starting molecule is rebuilt at the end of every turn",
         "It runs only at night", "It repeats the light-driven stage", "It turns light into heat"], "Calvin cycle",
         "The five-carbon acceptor is regenerated at the end of each turn, so the cycle can turn again."),
        ("What happens in carbon fixation?", ["Carbon dioxide is attached to RuBP", "Water is split",
         "ATP is made", "Oxygen is released"], "Carbon fixation",
         "Carbon fixation attaches carbon dioxide to RuBP."),
        ("Which enzyme catalyses carbon fixation?", ["RuBisCO", "ATP synthase", "Amylase", "Catalase"],
         "RuBisCO", "RuBisCO is the enzyme that catalyses carbon fixation."),
        ("How many G3P molecules make one glucose molecule?", ["Two", "One", "Three", "Six"], "Glucose",
         "Glucose is a six-carbon sugar made from two G3P molecules."),
    ],
    # Not taken: the presenter takes this one live (see docs/demo-script.md, DEMO_ANSWERS):
    # answering the three Calvin-cycle questions wrong drops the cycle from "learning" to "weak"
    # and makes the light reactions the root cause.
    "Calvin cycle check": [
        ("Why does the Calvin cycle slow down in dim light?", ["Its energy supply from the light-driven stage "
         "runs short", "Dim light cools the leaf too much", "It needs green light to run",
         "It only runs at night"], "Calvin cycle",
         "The Calvin cycle runs on energy carriers made by the light-driven first stage."),
        ("What does one turn of the Calvin cycle add to the growing sugar?", ["One carbon atom",
         "One oxygen atom", "A whole sugar molecule", "One water molecule"], "Calvin cycle",
         "Each turn fixes one carbon atom."),
        ("What has to be rebuilt at the end of every turn of the Calvin cycle?", ["The five-carbon acceptor "
         "molecule", "The leaf's pigments", "The water supply", "The cell membrane"], "Calvin cycle",
         "The acceptor molecule is regenerated so the cycle can turn again."),
        ("Which molecule accepts carbon dioxide in carbon fixation?", ["RuBP", "NADPH", "Glucose", "Oxygen"],
         "Carbon fixation", "RuBP is the five-carbon sugar that accepts carbon dioxide."),
        # Answered right in the demo: about RuBisCO, which the Calvin cycle builds on, so it is no evidence
        # about the cycle itself (a right answer naming the cycle would lift its mastery after three misses).
        ("What does the enzyme RuBisCO do?", ["It attaches carbon dioxide to RuBP", "It splits water",
         "It absorbs green light", "It stores starch"], "RuBisCO",
         "RuBisCO catalyses carbon fixation: it attaches carbon dioxide to RuBP."),
    ],
}
DEMO_QUIZ = "Calvin cycle check"
#: What the presenter clicks in the demo quiz, in question order (docs/demo-script.md, e2e/contribution.spec.js).
DEMO_ANSWERS = [
    "It only runs at night", "One oxygen atom", "The water supply", "RuBP", "It attaches carbon dioxide to RuBP",
]

#: Deck -> cards: (front, back, topic).
DECKS = {
    "Lecture 1 cards - Light and pigments": [
        ("Light energy", "The energy carried by photons of sunlight.", "Light energy"),
        ("Chlorophyll", "The main photosynthetic pigment: absorbs red and blue light, reflects green.", "Chlorophyll"),
        ("Pigment", "A molecule that absorbs some wavelengths of light and reflects others.", "Pigment"),
        ("Carotenoids", "Accessory pigments that pass absorbed energy on to chlorophyll.", "Carotenoids"),
        ("Thylakoid", "A flattened membrane sac inside the chloroplast that holds the pigments.", "Thylakoids"),
        ("Stroma", "The fluid around the thylakoids.", "Stroma"),
    ],
    "Lecture 2-3 cards - Light reactions and the Calvin cycle": [
        ("What do the light-dependent reactions release as a by-product?", "Oxygen, from splitting water.",
         "Light-dependent reactions"),
        ("Where do the light-dependent reactions take place?", "In the thylakoid membranes.",
         "Light-dependent reactions"),
        ("What do the light-dependent reactions require?", "Chlorophyll and light energy.",
         "Light-dependent reactions"),
        ("Photolysis", "The splitting of water by photosystem II; it releases oxygen.", "Photolysis"),
        ("ATP", "Adenosine triphosphate, the energy currency of the cell.", "ATP"),
        ("NADPH", "An electron carrier that delivers reducing power.", "NADPH"),
        ("RuBisCO", "The enzyme that catalyses carbon fixation.", "RuBisCO"),
        ("G3P", "A three-carbon sugar; two of them make one glucose.", "G3P"),
    ],
    "Lecture 3 cards - The Calvin cycle": [
        ("Calvin cycle", "The cycle of reactions in the stroma that fixes carbon dioxide into sugar.", "Calvin cycle"),
        ("Carbon fixation", "Attaching carbon dioxide to RuBP, catalysed by RuBisCO.", "Carbon fixation"),
    ],
}

#: The history, oldest first: (days ago, hour, kind, name, answers).
#: Quiz answers: index of the chosen option in the "correct first" list (0 = right).
#: Card answers: SM-2 quality 0-5 per card.
HISTORY = [
    (9, 18, "quiz", "Lecture 1 quiz - Light and pigments", [0, 0, 0, 0, 0, 2, 0, 0]),
    (8, 20, "cards", "Lecture 1 cards - Light and pigments", [5, 5, 5, 3, 4, 4]),
    (6, 19, "quiz", "Lecture 2 quiz - The light-dependent reactions", [0, 1, 0, 3, 0, 0]),
    (5, 21, "cards", "Lecture 2-3 cards - Light reactions and the Calvin cycle", [1, 2, 3, 2, 5, 4, 4, 4]),
    (4, 20, "chat", "detailed", "Why does the Calvin cycle need the light-dependent reactions?"),
    (3, 22, "chat", "hint", "How do the light-dependent reactions make ATP?"),
    (2, 17, "quiz", "Lecture 3 quiz - The Calvin cycle", [1, 2, 1, 0, 0, 0]),
    (2, 21, "chat", "hint", "Why do the light-dependent reactions need water?"),
    (1, 19, "cards", "Lecture 3 cards - The Calvin cycle", [4, 4]),
    (1, 21, "chat", "simple", "ক্যালভিন চক্রে ATP আর NADPH কোথা থেকে আসে?"),
]


@dataclass
class SeedResult:
    course: Course
    documents: dict = field(default_factory=dict)  # title -> status
    concepts: int = 0
    edges: int = 0
    history: str = "kept"


def _rotated(options: list[str], position: int) -> tuple[list[str], int]:
    """``options`` (correct first) rotated so the correct one lands at ``position``."""
    shift = position % len(options)
    rotated = options[-shift:] + options[:-shift] if shift else list(options)
    return rotated, shift


def _local_settings(use_model: bool):
    """Process inline and, unless asked otherwise, with the deterministic local provider."""
    overrides: dict[str, object] = {"CELERY_USE_BROKER": False, "LEARNER_BUILD_IN_THREAD": False}
    if not use_model:
        overrides.update(AI_PROVIDER="local", LEARNER_LLM_EXTRACTION=False)
    return override_settings(**overrides)


def seed(user, *, reset: bool = False, use_model: bool = False, log=logger.info) -> SeedResult:
    """Create (or refresh) the showcase course, its material, map and history for ``user``."""
    from apps.learner.extraction import build_concept_map
    from apps.learner.models import ConceptEdge, Concept

    if reset:
        removed = Course.objects.filter(owner=user, code=COURSE_CODE)
        if removed.exists():
            with transaction.atomic():
                removed.delete()
            log(f"Removed the old {COURSE_CODE} course.")
    course, _ = Course.objects.get_or_create(
        owner=user, code=COURSE_CODE,
        defaults={"title": COURSE_TITLE, "description": COURSE_DESCRIPTION, "color": "emerald"},
    )
    result = SeedResult(course=course)
    with _local_settings(use_model):
        documents = [_ensure_document(user, course, material, log) for material in MATERIALS]
        result.documents = {d.title: d.status for d in documents}
        built = build_concept_map(course)
        result.concepts, result.edges = built.concepts, built.edges
        if not _has_history(user, course):
            _make_history(user, course, documents, log)
            result.history = "created"
        # Past exam papers for the exam forecast (apps/learner/showcase/past_papers.py).
        from .past_papers import ensure_past_papers

        ensure_past_papers(user, course, log)
    result.concepts = Concept.objects.filter(course=course).count()
    result.edges = ConceptEdge.objects.filter(course=course).count()
    return result


def _ensure_document(user, course, material, log) -> Document:
    document = Document.objects.filter(owner=user, course=course, title=material.title).first()
    if document is not None and document.status == Document.Status.READY:
        _ensure_vectors(document, log)
        return document
    if document is None:
        payload = material_bytes(material)
        document = Document(owner=user, course=course, title=material.title, original_filename=material.filename,
                            file_type=material.file_type, file_size=len(payload))
        document.file.save(material.filename, ContentFile(payload), save=True)
    enqueue_processing(document)
    document.refresh_from_db()
    log(f"Document {material.title!r}: {document.status}.")
    return document


def _ensure_vectors(document, log) -> None:
    """Re-embed a ready document whose vectors are not in this vector store.

    The tutor finds a document only through its vectors.  A run that wrote them
    into another store (``CHROMA_DIR`` from another environment) left a course
    that answered every question with "not found in your material"; the chunks
    are in the database, so they are embedded again in place, which keeps the
    history that refers to them.
    """
    stored = VectorStore().count_for_document(str(document.pk))
    if stored >= document.chunk_count:
        return
    call_command("reindex_vectors", "--document", str(document.pk), stdout=StringIO())
    log(f"Document {document.title!r}: {stored} of {document.chunk_count} vectors were in the vector store; "
        f"re-embedded.")


def _has_history(user, course) -> bool:
    from apps.quizzes.models import QuizAttempt

    return QuizAttempt.objects.filter(user=user, course=course).exists()


def _make_history(user, course, documents, log) -> None:
    from apps.learner.linking import link_items
    from apps.learner.services import replay

    page_of = {d.title: d for d in documents}
    quizzes = {title: _create_quiz(user, course, title, questions, page_of) for title, questions in QUIZZES.items()}
    decks = {title: _create_deck(user, course, title, cards) for title, cards in DECKS.items()}
    link_items(course)
    now = timezone.now()
    chats = 0
    for days, hour, kind, name, payload in HISTORY:
        when = (now - timedelta(days=days)).replace(hour=hour, minute=12, second=0, microsecond=0)
        if kind == "quiz":
            _take_quiz(user, quizzes[name], payload, when)
        elif kind == "cards":
            _review_deck(user, decks[name], payload, when)
        else:
            chats += _ask_tutor(user, course, name, payload, when)
    replay(user, course)
    log(f"History: {sum(1 for h in HISTORY if h[2] == 'quiz')} quiz attempts, "
        f"{sum(len(h[4]) for h in HISTORY if h[2] == 'cards')} flashcard reviews, "
        f"{chats} tutor chats.")


def _create_quiz(user, course, title, questions, documents):
    from apps.quizzes.models import Question, Quiz

    quiz = Quiz.objects.create(user=user, course=course, title=title, difficulty="medium", source="manual",
                               topic_tags=sorted({q[2] for q in questions}))
    source = _source_document(title, documents)
    for order, (text, options, topic, explanation) in enumerate(questions):
        stored, correct = _rotated(options, order + len(title))
        Question.objects.create(quiz=quiz, text=text, options=stored, correct_index=correct, topic=topic,
                                explanation=explanation, order=order, source_document=source)
    return quiz


def _source_document(title, documents):
    """The lecture a quiz is about ("Lecture 2 quiz ..." -> "Lecture 2 - ..."); the demo quiz uses lecture 3."""
    lecture = title.split(" quiz", 1)[0] if title.startswith("Lecture") else "Lecture 3"
    return next((d for t, d in documents.items() if t.startswith(lecture + " ")), None)


def _create_deck(user, course, title, cards):
    from apps.quizzes.models import Flashcard, FlashcardDeck

    deck = FlashcardDeck.objects.create(user=user, course=course, title=title)
    return deck, [Flashcard.objects.create(deck=deck, user=user, front=front, back=back, topic=topic)
                  for front, back, topic in cards]


def _take_quiz(user, quiz, chosen, when) -> None:
    """Grade and record one attempt exactly like the submit endpoint, dated ``when``."""
    from apps.core.models import UsageEvent
    from apps.learner.services import quiz_feedback
    from apps.quizzes.grading import grade_answers
    from apps.quizzes.models import QuestionResponse, QuizAttempt

    questions = list(quiz.questions.order_by("order"))
    answers = {}
    for question, pick in zip(questions, chosen):
        # ``pick`` indexes the "correct first" list; map it through the stored rotation.
        answers[str(question.id)] = (question.correct_index + pick) % len(question.options)
    summary = grade_answers(user, quiz.course, questions, answers)
    with transaction.atomic():
        grades = [summary.grades[q.id] for q in questions]
        earned = sum(g.score * q.points for g, q in zip(grades, questions))
        total = sum(q.points for q in questions)
        attempt = QuizAttempt.objects.create(
            quiz=quiz, user=user, course=quiz.course, answers={str(q.id): g.answer for q, g in zip(questions, grades)},
            score=round(earned, 2), total_points=total, correct_count=sum(1 for g in grades if g.is_correct),
            question_count=len(questions), percentage=round(earned / total * 100, 2) if total else 0.0,
            time_taken_seconds=60 * len(questions),
            incorrect_topics=sorted({q.topic for q, g in zip(questions, grades) if not g.is_correct and q.topic}),
        )
        QuestionResponse.objects.bulk_create([
            QuestionResponse(attempt=attempt, question=q, user=user, course=quiz.course, question_type=q.question_type,
                             answer=g.answer, score=g.score, is_correct=g.is_correct, feedback=g.feedback[:2000],
                             graded_by=g.graded_by)
            for q, g in zip(questions, grades)
        ])
        QuizAttempt.objects.filter(pk=attempt.pk).update(completed_at=when)
        QuestionResponse.objects.filter(attempt=attempt).update(created_at=when)
        event = UsageEvent.objects.create(
            user=user, course=quiz.course, event_type=UsageEvent.EventType.QUIZ_ATTEMPT,
            description=f"Scored {attempt.percentage:.0f}% on '{quiz.title}'", metadata={"attempt_id": str(attempt.id)},
        )
        UsageEvent.objects.filter(pk=event.pk).update(created_at=when)
    attempt.refresh_from_db()
    quiz_feedback(attempt)


def _review_deck(user, deck_and_cards, qualities, when) -> None:
    from apps.quizzes.reviews import record_review

    _, cards = deck_and_cards
    for i, (card, quality) in enumerate(zip(cards, qualities)):
        record_review(user, card, quality=quality, reviewed_at=when + timedelta(minutes=i))


def _ask_tutor(user, course, style, question, when) -> bool:
    """Ask through the tutor API in-process (retrieval, answer, verification), then date the chat."""
    from rest_framework.test import APIClient

    from apps.chat.models import ChatSession, Message
    from apps.learner.models import MasteryEvent

    client = APIClient(HTTP_HOST="127.0.0.1")
    client.force_authenticate(user)
    started = timezone.now()
    created = client.post("/api/chats/", {"course": str(course.id), "title": question[:60], "answer_style": style},
                          format="json")
    if created.status_code != 201:
        logger.warning("Showcase chat not created (%s): %s", created.status_code, created.content[:200])
        return False
    session_id = created.json()["id"]
    answer = client.post(f"/api/chats/{session_id}/ask/", {"question": question, "course": str(course.id),
                                                           "answer_style": style}, format="json")
    ok = answer.status_code < 400
    if not ok:
        logger.warning("Showcase tutor answer failed (%s): %s", answer.status_code, answer.content[:200])
    ChatSession.objects.filter(pk=session_id).update(created_at=when, updated_at=when + timedelta(minutes=2))
    Message.objects.filter(session_id=session_id, role=Message.Role.USER).update(created_at=when)
    Message.objects.filter(session_id=session_id).exclude(role=Message.Role.USER).update(
        created_at=when + timedelta(minutes=1))
    MasteryEvent.objects.filter(user=user, course=course, occurred_at__gte=started).update(occurred_at=when)
    return ok
