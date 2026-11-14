"""Settings for: teach-back mode (the student explains a concept, StudyMate checks it).

Applied from ``studymate/settings_parts/learning.py`` (the learner model's
area).  The helpers ``env_bool``, ``env_int`` and ``env_float`` come from the
settings namespace.
"""


def apply(ns: dict) -> None:
    env_bool = ns["env_bool"]
    env_int = ns["env_int"]
    env_float = ns["env_float"]

    #: Judge explanations with the language model when one is configured
    #: (off: the deterministic judge only).
    ns["TEACHBACK_LLM"] = env_bool("TEACHBACK_LLM", True)
    #: Weight (0..1) of a teach-back as a mastery observation; the
    #: observation's correctness is the explanation score / 100.
    ns["TEACHBACK_MASTERY_WEIGHT"] = env_float("TEACHBACK_MASTERY_WEIGHT", 0.5)
    #: Key points of the material an explanation is expected to cover.
    ns["TEACHBACK_KEY_POINTS"] = env_int("TEACHBACK_KEY_POINTS", 5)
    #: Share (0..1) of a key point's distinctive words a sentence must
    #: contain for the deterministic judge to count the point as covered.
    ns["TEACHBACK_COVERAGE_THRESHOLD"] = env_float("TEACHBACK_COVERAGE_THRESHOLD", 0.5)
    #: Passages of the material an explanation is checked against.
    ns["TEACHBACK_MAX_PASSAGES"] = env_int("TEACHBACK_MAX_PASSAGES", 10)
    #: Sentences checked per explanation (the rest are marked "not checked").
    ns["TEACHBACK_MAX_CLAIMS"] = env_int("TEACHBACK_MAX_CLAIMS", 24)
    #: Limits of an explanation.
    ns["TEACHBACK_MAX_CHARS"] = env_int("TEACHBACK_MAX_CHARS", 4000)
    ns["TEACHBACK_MIN_WORDS"] = env_int("TEACHBACK_MIN_WORDS", 15)
    ns["TEACHBACK_MIN_SENTENCES"] = env_int("TEACHBACK_MIN_SENTENCES", 2)
    #: Attempts returned by the history endpoint.
    ns["TEACHBACK_HISTORY_LIMIT"] = env_int("TEACHBACK_HISTORY_LIMIT", 20)

    ns["REST_FRAMEWORK"]["DEFAULT_THROTTLE_RATES"].update(
        {
            # Every check may call the model once (and counts as a tutor question).
            "teachback": f"{env_int('RATE_LIMIT_TEACHBACK', 30)}/hour",
        }
    )
