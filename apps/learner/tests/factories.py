"""Shared fixtures for the learner tests."""

from __future__ import annotations

from django.contrib.auth import get_user_model

from apps.courses.models import Course
from apps.documents.models import Chunk, Document
from apps.quizzes.models import Flashcard, FlashcardDeck, Question, Quiz

PHOTOSYNTHESIS_PAGES = [
    (
        1,
        "Light energy is the energy carried by sunlight. Chlorophyll is a green pigment that absorbs light energy "
        "in the chloroplast. The chloroplast is the organelle where photosynthesis happens.",
    ),
    (
        2,
        "The light reactions are the first stage of photosynthesis. The light reactions require chlorophyll and "
        "light energy to split water and make ATP and NADPH. ATP is the energy currency of the cell.",
    ),
    (
        3,
        "The Calvin cycle is the second stage of photosynthesis. The Calvin cycle builds on the light reactions: it "
        "uses ATP and NADPH from the light reactions to fix carbon dioxide into sugar. Carbon fixation is the step "
        "where carbon dioxide is attached to RuBP.",
    ),
    (
        4,
        "Photosynthesis is the process plants use to turn light energy into chemical energy. Photosynthesis "
        "depends on the light reactions and the Calvin cycle. Glucose is a sugar made by the Calvin cycle.",
    ),
]


def make_user(username="learner", **extra):
    return get_user_model().objects.create_user(username, f"{username}@example.com", "x-Strong-pass-123", **extra)


def make_course(user, code="BIO 101", title="Biology"):
    return Course.objects.create(owner=user, code=code, title=title)


def make_document(course, title="Photosynthesis slides", pages=PHOTOSYNTHESIS_PAGES, key_terms=None, summary=""):
    document = Document.objects.create(
        owner=course.owner,
        course=course,
        title=title,
        original_filename=f"{title}.pdf",
        file_type=Document.FileType.PDF,
        status=Document.Status.READY,
        page_count=len(pages),
        key_terms=key_terms if key_terms is not None else ["Calvin cycle", "Light reactions", "Chlorophyll"],
        summary=summary,
    )
    offset = 0
    for index, (page, text) in enumerate(pages):
        Chunk.objects.create(
            document=document, owner=course.owner, course=course, index=index, text=text,
            page_number=page, char_start=offset, char_end=offset + len(text),
        )
        offset += len(text)
    return document


def make_quiz(course, questions, title="Photosynthesis quiz"):
    """``questions``: list of (text, options, correct_index, topic)."""
    quiz = Quiz.objects.create(user=course.owner, course=course, title=title)
    rows = []
    for order, (text, options, correct, topic) in enumerate(questions):
        rows.append(Question.objects.create(
            quiz=quiz, text=text, options=options, correct_index=correct, topic=topic, order=order,
        ))
    return quiz, rows


def make_deck(course, cards, title="Cards"):
    """``cards``: list of (front, back, topic)."""
    deck = FlashcardDeck.objects.create(user=course.owner, course=course, title=title)
    rows = [
        Flashcard.objects.create(deck=deck, user=course.owner, front=front, back=back, topic=topic)
        for front, back, topic in cards
    ]
    return deck, rows


CALVIN_QUESTIONS = [
    ("What does the Calvin cycle produce?", ["Sugar", "Oxygen", "Water", "Light"], 0, ""),
    ("Where does the Calvin cycle get its ATP?", ["From the light reactions", "From soil", "From roots", "None"], 0, ""),
    ("Which molecule is fixed in the Calvin cycle?", ["Carbon dioxide", "Nitrogen", "Oxygen", "Helium"], 0, ""),
    ("What do the light reactions split?", ["Water", "Glucose", "Starch", "Salt"], 0, ""),
    ("Which pigment absorbs light energy?", ["Chlorophyll", "Keratin", "Melanin", "Insulin"], 0, ""),
]
