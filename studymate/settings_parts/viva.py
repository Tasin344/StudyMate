"""Settings for: the viva simulator (a rehearsed oral exam on the student's own material).

Applied from ``studymate/settings_parts/learning.py`` (the learner model's
area).  The helpers ``env_bool``, ``env_int`` and ``env_float`` come from the
settings namespace.
"""


def apply(ns: dict) -> None:
    env_bool = ns["env_bool"]
    env_int = ns["env_int"]
    env_float = ns["env_float"]

    #: Let the language model write the questions, rubric scores and examiner
    #: reactions when one is configured (off: templates and the deterministic
    #: rubric only).
    ns["VIVA_LLM"] = env_bool("VIVA_LLM", True)
    #: Main questions a student may ask for (the examiner's plan length).
    ns["VIVA_MIN_QUESTIONS"] = env_int("VIVA_MIN_QUESTIONS", 5)
    ns["VIVA_MAX_QUESTIONS"] = env_int("VIVA_MAX_QUESTIONS", 8)
    #: Probing follow-ups and retries after a hint per main question.
    ns["VIVA_MAX_FOLLOW_UPS"] = env_int("VIVA_MAX_FOLLOW_UPS", 2)
    #: Answer score (0-100) from which an answer is strong, and below which it is weak.
    ns["VIVA_STRONG_SCORE"] = env_int("VIVA_STRONG_SCORE", 75)
    ns["VIVA_WEAK_SCORE"] = env_int("VIVA_WEAK_SCORE", 45)
    #: Key points of the material an "explain" question expects.
    ns["VIVA_EXPECTED_POINTS"] = env_int("VIVA_EXPECTED_POINTS", 3)
    #: Weight (0..1) of a main answer as a mastery observation; follow-ups count half.
    ns["VIVA_MASTERY_WEIGHT"] = env_float("VIVA_MASTERY_WEIGHT", 0.5)
    #: Concepts whose question scored below this (0-100) are listed to revise.
    ns["VIVA_REVISE_BELOW"] = env_int("VIVA_REVISE_BELOW", 60)
    #: Limit of one answer.
    ns["VIVA_MAX_ANSWER_CHARS"] = env_int("VIVA_MAX_ANSWER_CHARS", 3000)
    #: Sessions returned by the history endpoint.
    ns["VIVA_HISTORY_LIMIT"] = env_int("VIVA_HISTORY_LIMIT", 20)

    ns["REST_FRAMEWORK"]["DEFAULT_THROTTLE_RATES"].update(
        {
            # Starting a viva may call the model once (and counts as one generation).
            "viva_start": f"{env_int('RATE_LIMIT_VIVA_START', 20)}/hour",
            # Every answer may call the model twice (and counts as one tutor question).
            "viva_answer": f"{env_int('RATE_LIMIT_VIVA_ANSWER', 120)}/hour",
        }
    )
