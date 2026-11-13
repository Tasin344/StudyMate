"""Linking quiz questions and flashcards to the concepts of their course.

An item is linked by (1) its topic tag when it names a concept, (2) concept
names or aliases found in its text (the question stem counts more than the
answer), and (3) failing both, TF-IDF similarity to the concept's name and
definition.  Links made here are replaced on every run; ``manual`` links are
left alone.
"""

from __future__ import annotations

from dataclasses import dataclass

from django.db import transaction

from apps.quizzes.models import Flashcard, Question

from .models import Concept, FlashcardConcept, LinkMethod, QuestionConcept
from .text import TfIdf, content_tokens, key_tokens, normalize_key, singular

STEM_WEIGHT = 1.0
ANSWER_WEIGHT = 0.7
MAX_LINKS = 3
SIMILARITY_MIN = 0.12


@dataclass
class ConceptIndex:
    """Concept phrases and a similarity space for one course."""

    concepts: list[Concept]

    def __post_init__(self):
        self.by_key: dict[str, Concept] = {}
        self.phrases: list[tuple[tuple[str, ...], Concept]] = []
        for concept in self.concepts:
            for key in [concept.key, *(concept.aliases or [])]:
                if key and key not in self.by_key:
                    self.by_key[key] = concept
                tokens = tuple(singular(t) for t in key.split()) if key else ()
                if tokens:
                    self.phrases.append((tokens, concept))
        self.phrases.sort(key=lambda item: -len(item[0]))
        docs = [content_tokens(f"{c.name} {c.name} {c.description}") for c in self.concepts]
        self.space = TfIdf(docs)
        self.vectors = [self.space.vector(tokens) for tokens in docs]

    def find(self, text: str) -> list[tuple[Concept, int]]:
        """Concepts named in ``text`` (longest match wins), with their phrase length."""
        tokens = key_tokens(text)
        taken = [False] * len(tokens)
        found: dict[int, tuple[Concept, int]] = {}
        for phrase, concept in self.phrases:
            n = len(phrase)
            for i in range(len(tokens) - n + 1):
                if tokens[i:i + n] == list(phrase) and not any(taken[i:i + n]):
                    for j in range(i, i + n):
                        taken[j] = True
                    best = found.get(concept.pk)
                    if best is None or best[1] < n:
                        found[concept.pk] = (concept, n)
        return list(found.values())

    def most_similar(self, text: str) -> tuple[Concept, float] | None:
        vec = self.space.vector(content_tokens(text))
        if not vec:
            return None
        best, best_score = None, 0.0
        for concept, cvec in zip(self.concepts, self.vectors):
            score = TfIdf.cosine(vec, cvec)
            if score > best_score:
                best, best_score = concept, score
        if best is None or best_score < SIMILARITY_MIN:
            return None
        return best, best_score


def concept_links(index: ConceptIndex, *, topic: str, stem: str, answer: str) -> list[tuple[Concept, float, str]]:
    """The concepts an item is about: ``[(concept, weight, method)]``, strongest first."""
    links: dict[int, tuple[Concept, float, str, int]] = {}

    def add(concept, weight, method, specificity):
        current = links.get(concept.pk)
        if current is None or (weight, specificity) > (current[1], current[3]):
            links[concept.pk] = (concept, weight, method, specificity)

    topic_key = normalize_key(topic) if topic else ""
    if topic_key and topic_key in index.by_key:
        add(index.by_key[topic_key], STEM_WEIGHT, LinkMethod.TOPIC, 99)
    for concept, n in index.find(stem):
        add(concept, STEM_WEIGHT, LinkMethod.TERM, n)
    for concept, n in index.find(answer):
        add(concept, ANSWER_WEIGHT, LinkMethod.TERM, n)
    if not links:
        similar = index.most_similar(f"{topic} {stem} {answer}")
        if similar:
            concept, score = similar
            add(concept, round(min(0.6, max(0.3, score)), 3), LinkMethod.SIMILARITY, 0)
    ranked = sorted(links.values(), key=lambda item: (-item[1], -item[3], item[0].order))
    return [(concept, weight, method) for concept, weight, method, _ in ranked[:MAX_LINKS]]


def _question_parts(question: Question) -> tuple[str, str]:
    return question.text, f"{question.correct_answer} {question.explanation}"


def link_items(course, *, questions=None, flashcards=None, only_unlinked: bool = False) -> dict:
    """(Re)link the course's questions and flashcards (or just the ones given)."""
    concepts = list(Concept.objects.filter(course=course))
    if questions is None:
        questions = Question.objects.filter(quiz__course=course)
    if flashcards is None:
        flashcards = Flashcard.objects.filter(deck__course=course)
    questions, flashcards = list(questions), list(flashcards)
    if only_unlinked:
        linked_q = set(QuestionConcept.objects.filter(question__in=questions).values_list("question_id", flat=True))
        linked_f = set(
            FlashcardConcept.objects.filter(flashcard__in=flashcards).values_list("flashcard_id", flat=True))
        questions = [q for q in questions if q.pk not in linked_q]
        flashcards = [f for f in flashcards if f.pk not in linked_f]
    if not concepts or not (questions or flashcards):
        return {"questions": 0, "flashcards": 0}

    index = ConceptIndex(concepts)
    q_rows, f_rows = [], []
    for question in questions:
        stem, answer = _question_parts(question)
        for concept, weight, method in concept_links(index, topic=question.topic, stem=stem, answer=answer):
            q_rows.append(QuestionConcept(question=question, concept=concept, weight=weight, method=method))
    for card in flashcards:
        for concept, weight, method in concept_links(index, topic=card.topic, stem=card.front, answer=card.back):
            f_rows.append(FlashcardConcept(flashcard=card, concept=concept, weight=weight, method=method))

    with transaction.atomic():
        QuestionConcept.objects.filter(question__in=questions).exclude(method=LinkMethod.MANUAL).delete()
        FlashcardConcept.objects.filter(flashcard__in=flashcards).exclude(method=LinkMethod.MANUAL).delete()
        QuestionConcept.objects.bulk_create(q_rows, ignore_conflicts=True)
        FlashcardConcept.objects.bulk_create(f_rows, ignore_conflicts=True)
    return {"questions": len({r.question_id for r in q_rows}), "flashcards": len({r.flashcard_id for r in f_rows})}
