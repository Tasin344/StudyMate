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
    # The "-latest" aliases (the app's default is gemini-flash-lite-latest),
    # priced like the versions they point to at the time of writing.
    "gemini-flash-lite-latest": (0.10, 0.40),
    "gemini-flash-latest": (0.30, 2.50),
    "gemini-pro-latest": (1.25, 10.00),
    "text-embedding-004": (0.0, 0.0),
    "gemini-embedding-001": (0.15, 0.0),
    "local-fallback": (0.0, 0.0),
    # OpenRouter's free models (any other ``:free`` model is free as well,
    # see apps.core.usage.model_price).
    "nvidia/nemotron-3-ultra-550b-a55b:free": (0.0, 0.0),
    "google/gemma-4-31b-it:free": (0.0, 0.0),
    "openrouter/free": (0.0, 0.0),
}

#: The OpenRouter models tried in order (sent as the ``models`` fallback list).
DEFAULT_OPENROUTER_MODELS = (
    "nvidia/nemotron-3-ultra-550b-a55b:free,openrouter/free,google/gemma-4-31b-it:free"
)

#: ``AI_PROVIDER`` values: ``auto`` picks OpenRouter when its key is set,
#: else Gemini when its key is set, else the local fallback.
AI_PROVIDERS = ("auto", "openrouter", "gemini", "local")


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

    # -- text provider: OpenRouter -> Gemini -> local fallback -------------
    provider = os.getenv("AI_PROVIDER", "auto").strip().lower() or "auto"
    if provider not in AI_PROVIDERS:
        logger.warning("Ignoring invalid AI_PROVIDER %r; using auto.", provider)
        provider = "auto"
    ns["AI_PROVIDER"] = provider
    # The test suite never talks to a real model, whatever .env says.
    running_tests = ns.get("_running_tests", lambda: False)()
    ns["OPENROUTER_API_KEY"] = "" if running_tests else os.getenv("OPENROUTER_API_KEY", "").strip()
    ns["OPENROUTER_MODELS"] = [
        name.strip()
        for name in (os.getenv("OPENROUTER_MODELS", "") or DEFAULT_OPENROUTER_MODELS).split(",")
        if name.strip()
    ]
    ns["OPENROUTER_URL"] = os.getenv(
        "OPENROUTER_URL", "https://openrouter.ai/api/v1/chat/completions"
    ).strip()
    #: Seconds to wait for a response (between streamed bytes when streaming).
    ns["OPENROUTER_TIMEOUT"] = max(5.0, env_float("OPENROUTER_TIMEOUT", 60.0))
    #: Retries of a 429/5xx/network failure before the next provider is used.
    ns["OPENROUTER_MAX_RETRIES"] = max(0, env_int("OPENROUTER_MAX_RETRIES", 2))
    #: Longest Retry-After (seconds) honoured before giving up on OpenRouter.
    ns["OPENROUTER_MAX_RETRY_WAIT"] = max(0.0, env_float("OPENROUTER_MAX_RETRY_WAIT", 8.0))
    #: Consecutive failures after which OpenRouter is skipped for a while.
    ns["OPENROUTER_BREAKER_THRESHOLD"] = max(1, env_int("OPENROUTER_BREAKER_THRESHOLD", 3))
    ns["OPENROUTER_BREAKER_COOLDOWN"] = max(1, env_int("OPENROUTER_BREAKER_COOLDOWN", 120))
    #: Optional ``HTTP-Referer`` sent to OpenRouter (the public site URL).
    ns["OPENROUTER_SITE_URL"] = os.getenv("OPENROUTER_SITE_URL", "").strip()
    #: Proxy for outbound AI calls, e.g. ``socks5h://127.0.0.1:9050``.
    # Blank in tests: no test may reach a real provider through the proxy.
    ns["AI_HTTP_PROXY"] = "" if running_tests else os.getenv("AI_HTTP_PROXY", "").strip()

    # Which embedder builds the vector index: ``auto`` uses Gemini embeddings
    # when a Gemini key is set (local otherwise), ``gemini`` / ``local`` pin
    # it. The index holds vectors of ONE embedder: after changing this (or
    # adding a Gemini key under ``auto``) run ``manage.py reindex_vectors``.
    embeddings = "auto" if running_tests else (os.getenv("AI_EMBEDDINGS", "auto").strip().lower() or "auto")
    if embeddings not in ("auto", "gemini", "local"):
        logger.warning("Ignoring invalid AI_EMBEDDINGS %r; using auto.", embeddings)
        embeddings = "auto"
    ns["AI_EMBEDDINGS"] = embeddings
    # With a SOCKS proxy (Tor): when Google answers with its HTML 403 page (a
    # blocked exit node), retry on a new circuit instead of failing.
    ns["AI_PROXY_ROTATE_ON_BLOCK"] = ns["env_bool"]("AI_PROXY_ROTATE_ON_BLOCK", False)
    ns["AI_PROXY_MAX_ROTATIONS"] = max(0, env_int("AI_PROXY_MAX_ROTATIONS", 8))
    # Minutes the Gemini client uses the direct connection after Google blocked
    # every proxy circuit (a direct path without internet sends it back at
    # once). 0 = never leave the proxy; 0 in tests.
    ns["AI_PROXY_DIRECT_MINUTES"] = 0.0 if running_tests else max(0.0, env_float("AI_PROXY_DIRECT_MINUTES", 30.0))
    # Blocked circuits before the direct connection is tried (the rest of
    # AI_PROXY_MAX_ROTATIONS is used if the direct path has no internet).
    ns["AI_PROXY_DIRECT_AFTER"] = max(0, env_int("AI_PROXY_DIRECT_AFTER", 3))
    # Seconds: one Gemini HTTP request, and one whole call including retries
    # and proxy circuit changes. Past the deadline the answer falls back to the
    # local provider (0 = no limit).
    ns["GEMINI_REQUEST_TIMEOUT"] = max(0.0, env_float("GEMINI_REQUEST_TIMEOUT", 60.0))
    ns["GEMINI_CALL_DEADLINE"] = max(0.0, env_float("GEMINI_CALL_DEADLINE", 90.0))
    # Gemini models tried in order when the main one is busy (503 "high demand")
    # or out of its free quota (429): each model has its own capacity and quota.
    # Empty in tests (the tests that need it set it).
    fallback_models = os.getenv("GEMINI_FALLBACK_MODELS", "gemini-3.1-flash-lite")
    ns["GEMINI_FALLBACK_MODELS"] = [] if running_tests else [m.strip() for m in fallback_models.split(",") if m.strip()]
    # Skip a model for a while after it answered 429/503 (apps/ai_engine/gemini_client._rest); off in
    # tests, whose fake models fail on purpose test after test.
    ns["GEMINI_MODEL_REST"] = not running_tests
    # "Solve the questions of the attached PDF" (apps/api/chat_solve.py): the model reads
    # the file itself up to this size and page count; larger documents go as their text.
    ns["SOLVE_MAX_FILE_MB"] = max(1, env_int("SOLVE_MAX_FILE_MB", 20))
    ns["SOLVE_MAX_PAGES"] = max(1, env_int("SOLVE_MAX_PAGES", 40))
    ns["SOLVE_MAX_TEXT_CHARS"] = max(2000, env_int("SOLVE_MAX_TEXT_CHARS", 60000))
    ns["SOLVE_MAX_OUTPUT_TOKENS"] = max(1024, env_int("SOLVE_MAX_OUTPUT_TOKENS", 16384))

    # -- self-checking tutor ------------------------------------------------
    #: Verify every tutor answer sentence by sentence after it was streamed.
    ns["TUTOR_VERIFY_ENABLED"] = ns["env_bool"]("TUTOR_VERIFY_ENABLED", True)
    #: Use the language model as the judge (one batched call per answer);
    #: off, or when no model is available, the deterministic judge is used.
    ns["TUTOR_VERIFY_LLM_JUDGE"] = ns["env_bool"]("TUTOR_VERIFY_LLM_JUDGE", True)
    #: Sentences checked per answer (the rest are reported as unchecked).
    ns["TUTOR_VERIFY_MAX_CLAIMS"] = max(1, env_int("TUTOR_VERIFY_MAX_CLAIMS", 14))
    #: Check strict mode's rewrite with the model too (slower on free models);
    #: off, the rewrite is checked by the deterministic judge.
    ns["TUTOR_STRICT_RECHECK_LLM"] = ns["env_bool"]("TUTOR_STRICT_RECHECK_LLM", False)

    # Bills model calls that no view recorded to the signed-in user.
    ns["MIDDLEWARE"].append("apps.core.middleware.AIUsageMiddleware")

    # -- voice input (POST /api/ai/transcribe/) ----------------------------
    #: Longest recording, in seconds (the browser stops recording there).
    ns["VOICE_MAX_SECONDS"] = max(5, env_int("VOICE_MAX_SECONDS", 120))
    #: Largest upload in bytes (16 kHz mono WAV is 32 000 bytes a second).
    ns["VOICE_MAX_BYTES"] = max(64 * 1024, env_int("VOICE_MAX_BYTES", 4 * 1024 * 1024))
    #: Transcriptions per user and hour (on top of AI_RATE_LIMIT_PER_MINUTE).
    ns["REST_FRAMEWORK"]["DEFAULT_THROTTLE_RATES"]["transcribe"] = (
        f"{max(1, env_int('RATE_LIMIT_TRANSCRIBE', 60))}/hour"
    )
