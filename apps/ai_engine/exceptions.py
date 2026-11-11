"""Exceptions raised by the AI engine."""

from __future__ import annotations


class AIEngineError(Exception):
    """Base class for all AI engine failures."""


class APIKeyMissingError(AIEngineError):
    """Raised when no Gemini API key is configured."""


class GeminiError(AIEngineError):
    """Raised when the Gemini API returns an error."""

    def __init__(self, message: str, *, retryable: bool = False, status_code: int | None = None):
        super().__init__(message)
        self.retryable = retryable
        self.status_code = status_code


class RateLimitError(GeminiError):
    """Raised when the Gemini API rate limit is hit."""


class StructuredOutputError(AIEngineError):
    """Raised when the model does not return valid, schema-conforming JSON."""


class VectorStoreError(AIEngineError):
    """Raised on unrecoverable ChromaDB failures."""
