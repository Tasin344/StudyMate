"""Settings for: reading scanned PDFs (pages without selectable text).

A PDF page without a text layer (a scan, a phone photo of notes) is read by the
configured Gemini model (document understanding, Bangla included); see
``apps/ai_engine/ocr.py`` and
docs/superpowers/specs/2026-11-19-youtube-suggestions-design.md.
The helpers ``env_bool``, ``env_int`` and ``env_float`` come from the
settings namespace.
"""

import os


def apply(ns: dict) -> None:
    env_int = ns["env_int"]
    env_float = ns["env_float"]

    #: Read pages without selectable text with the model (needs GEMINI_API_KEY).
    ns["OCR_ENABLED"] = ns["env_bool"]("OCR_ENABLED", True)
    #: The Gemini model that reads the pages; blank = GEMINI_TEXT_MODEL.
    ns["OCR_MODEL"] = os.getenv("OCR_MODEL", "").strip()
    #: Pages per request, and the size of the pages sent in one request (bytes).
    ns["OCR_BATCH_PAGES"] = max(1, env_int("OCR_BATCH_PAGES", 4))
    ns["OCR_BATCH_MAX_BYTES"] = max(1, env_int("OCR_BATCH_MAX_BYTES", 4_000_000))
    #: Pages read per document; later scanned pages are skipped (and logged).
    ns["OCR_MAX_PAGES"] = max(1, env_int("OCR_MAX_PAGES", 60))
    #: A page with fewer selectable characters than this is read as a scan
    #: (scanner apps stamp "Scanned with CamScanner" on image-only pages).
    ns["OCR_MIN_PAGE_CHARS"] = max(1, env_int("OCR_MIN_PAGE_CHARS", 32))
    #: Seconds for one request (uploading pages through Tor is slow), and for
    #: one batch including retries and new proxy circuits.
    ns["OCR_REQUEST_TIMEOUT"] = max(10.0, env_float("OCR_REQUEST_TIMEOUT", 180.0))
    ns["OCR_CALL_DEADLINE"] = max(0.0, env_float("OCR_CALL_DEADLINE", 360.0))
    #: Output budget per request (Bangla needs several tokens per word).
    ns["OCR_MAX_OUTPUT_TOKENS"] = max(1024, env_int("OCR_MAX_OUTPUT_TOKENS", 16384))
    #: Without a Celery worker documents are processed in the upload request;
    #: a PDF whose pages the model must read is processed in a background
    #: thread instead, so the request returns at once (off in the test suite).
    ns["OCR_IN_BACKGROUND"] = ns["env_bool"]("OCR_IN_BACKGROUND", not ns.get("CHROMA_IS_TEST_STORE", False))
