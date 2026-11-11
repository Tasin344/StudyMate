"""Quiz app models.

Re-exported here so that ``from apps.quizzes.models import Quiz`` works and
Django's app registry finds every model module.
"""

from .flashcard import Flashcard, FlashcardDeck
from .quiz import Question, Quiz, QuizAttempt

__all__ = [
    "Flashcard",
    "FlashcardDeck",
    "Question",
    "Quiz",
    "QuizAttempt",
]
