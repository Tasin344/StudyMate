"""The default consent text of a new study, read from docs/research/consent.md.

The document holds the English and the Bangla text between the markers
``<!-- consent:en -->`` ... ``<!-- /consent:en -->`` (and ``bn``), so the
form students sign is the reviewed document itself, not a copy in code.
"""

from __future__ import annotations

import logging
import re
from functools import lru_cache
from pathlib import Path

from django.conf import settings

logger = logging.getLogger(__name__)

CONSENT_DOC = Path(settings.BASE_DIR) / "docs" / "research" / "consent.md"
VERSION = re.compile(r"^Consent form version:\s*(\S+)", re.MULTILINE)


@lru_cache(maxsize=1)
def default_consent() -> dict:
    """``{"version": ..., "en": ..., "bn": ...}`` from the consent document."""
    try:
        text = CONSENT_DOC.read_text(encoding="utf-8")
    except OSError:
        logger.warning("research: consent document %s is missing", CONSENT_DOC)
        return {"version": "1.0", "en": "", "bn": ""}
    sections = {}
    for language in ("en", "bn"):
        match = re.search(rf"<!-- consent:{language} -->(.*?)<!-- /consent:{language} -->", text, re.DOTALL)
        sections[language] = match.group(1).strip() if match else ""
    version = VERSION.search(text)
    return {"version": version.group(1) if version else "1.0", **sections}
