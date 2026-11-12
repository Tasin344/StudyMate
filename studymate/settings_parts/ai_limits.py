"""Settings for: AI quotas, cost accounting, upload caps, prompt-injection guard, shared search index, tutor modes.

``apply(ns)`` receives the namespace of ``studymate.settings`` and may add or
change settings in it, e.g. ``ns["INSTALLED_APPS"].append("apps.x")`` or
``ns["MY_SETTING"] = ns["env_int"]("MY_SETTING", 10)``.  The helpers
``env_bool``, ``env_int`` and ``env_float`` are available in ``ns``.
"""

from __future__ import annotations

import json
import logging
import os

logger = logging.getLogger("studymate.settings")

#: USD per 1M tokens as ``(input, output)``.  Keys are model names without
#: the ``models/`` prefix.  Override or extend with the ``AI_MODEL_PRICES``
#: environment variable, a JSON object such as
#: ``{"gemini-2.0-flash": [0.10, 0.40]}``.  A model that is not listed is
#: recorded with a cost of 0 and a warning in the log.
DEFAULT_MODEL_PRICES: dict[str, tuple[float, float]] = {
    "gemini-2.0-flash": (0.10, 0.40),
    "gemini-2.0-flash-lite": (0.075, 0.30),
    "gemini-2.5-flash": (0.30, 2.50),
    "gemini-2.5-flash-lite": (0.10, 0.40),
    "gemini-2.5-pro": (1.25, 10.00),
    "text-embedding-004": (0.0, 0.0),
    "gemini-embedding-001": (0.15, 0.0),
    "local-fallback": (0.0, 0.0),
}


def model_prices_from_env(raw: str | None) -> dict[str, tuple[float, float]]:
    """Merge the JSON price override in ``raw`` over the defaults.

    A malformed override is logged and ignored, so a typo in the
    environment cannot stop the server from booting.
    """
    prices = dict(DEFAULT_MODEL_PRICES)
    if not raw or not raw.strip():
        return prices
    try:
        data = json.loads(raw)
        if not isinstance(data, dict):
            raise ValueError("expected a JSON object")
        for model, pair in data.items():
            price_in, price_out = pair
            prices[str(model).removeprefix("models/")] = (float(price_in), float(price_out))
    except (TypeError, ValueError) as exc:
        logger.warning("Ignoring invalid AI_MODEL_PRICES: %s", exc)
        return dict(DEFAULT_MODEL_PRICES)
    return prices


def apply(ns: dict) -> None:
    env_int = ns["env_int"]
    env_float = ns["env_float"]

    # -- cost accounting -------------------------------------------------
    ns["AI_MODEL_PRICES"] = model_prices_from_env(os.getenv("AI_MODEL_PRICES"))
    #: Rough characters-per-token ratio used when the API reports no usage.
    ns["AI_CHARS_PER_TOKEN"] = max(1, env_int("AI_CHARS_PER_TOKEN", 4))

    # -- daily per-user quota (staff are exempt) ---------------------------
    ns["AI_DAILY_QUESTION_LIMIT"] = env_int("AI_DAILY_QUESTION_LIMIT", 100)
    ns["AI_DAILY_GENERATION_LIMIT"] = env_int("AI_DAILY_GENERATION_LIMIT", 20)
    ns["AI_DAILY_COST_LIMIT_USD"] = env_float("AI_DAILY_COST_LIMIT_USD", 0.50)

    # -- platform spend alert (emails settings.ADMINS once per day) --------
    ns["AI_DAILY_PLATFORM_BUDGET_USD"] = env_float("AI_DAILY_PLATFORM_BUDGET_USD", 5.0)

    # -- upload caps --------------------------------------------------------
    ns["MAX_DOCUMENT_PAGES"] = env_int("MAX_DOCUMENT_PAGES", 300)
    ns["MAX_DOCUMENTS_PER_COURSE"] = env_int("MAX_DOCUMENTS_PER_COURSE", 50)
    ns["MAX_STORAGE_MB_PER_USER"] = env_int("MAX_STORAGE_MB_PER_USER", 500)

    # -- prompt-injection guard -------------------------------------------
    #: Score (0..1) at which retrieved text is flagged as an injection attempt.
    ns["AI_INJECTION_THRESHOLD"] = env_float("AI_INJECTION_THRESHOLD", 0.5)

    # -- shared BM25 index ------------------------------------------------
    #: Indexes kept per worker process (LRU), validated against the shared
    #: per-(user, course) version in the cache.
    ns["BM25_LOCAL_CACHE_SIZE"] = max(1, env_int("BM25_LOCAL_CACHE_SIZE", 64))
    #: Lifetime of the tokenized corpus in the shared cache, in seconds.
    ns["BM25_SHARED_CACHE_TIMEOUT"] = env_int("BM25_SHARED_CACHE_TIMEOUT", 24 * 3600)
    #: Corpora with more chunks than this are not copied into the shared cache.
    ns["BM25_SHARED_CACHE_MAX_CHUNKS"] = env_int("BM25_SHARED_CACHE_MAX_CHUNKS", 20000)

    # Bills model calls that no view recorded to the signed-in user.
    ns["MIDDLEWARE"].append("apps.core.middleware.AIUsageMiddleware")
