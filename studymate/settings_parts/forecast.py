"""Settings for: the past-paper exam forecast (``apps.learner.papers``, ``apps.learner.forecast``).

Applied from ``studymate/settings_parts/learning.py`` (the learner model's
area).  The helpers ``env_bool``, ``env_int`` and ``env_float`` come from the
settings namespace.
"""


def apply(ns: dict) -> None:
    env_bool = ns["env_bool"]
    env_int = ns["env_int"]
    env_float = ns["env_float"]

    #: Split papers with the language model when one is configured; its split
    #: is used only when it agrees with the numbering heuristic.
    ns["FORECAST_LLM_SEGMENTATION"] = env_bool("FORECAST_LLM_SEGMENTATION", True)
    #: Characters of a paper sent to the model.
    ns["FORECAST_MAX_PAPER_CHARS"] = env_int("FORECAST_MAX_PAPER_CHARS", 30000)
    #: Limits of an upload.
    ns["FORECAST_MAX_PAPER_PAGES"] = env_int("FORECAST_MAX_PAPER_PAGES", 30)
    ns["FORECAST_MAX_PAPERS_PER_COURSE"] = env_int("FORECAST_MAX_PAPERS_PER_COURSE", 20)
    #: Recency weighting: a paper's weight is DECAY ** (years before the newest paper).
    ns["FORECAST_RECENCY_DECAY"] = env_float("FORECAST_RECENCY_DECAY", 0.7)
    #: Risk bands, as the share of a paper's marks likely to be lost.
    ns["FORECAST_HIGH_RISK"] = env_float("FORECAST_HIGH_RISK", 0.06)
    ns["FORECAST_MEDIUM_RISK"] = env_float("FORECAST_MEDIUM_RISK", 0.025)
    #: Past questions shown per concept.
    ns["FORECAST_QUESTIONS_PER_CONCEPT"] = env_int("FORECAST_QUESTIONS_PER_CONCEPT", 8)
    #: Practice set: questions per set, and concepts it covers when none are chosen.
    ns["FORECAST_PRACTICE_QUESTIONS"] = env_int("FORECAST_PRACTICE_QUESTIONS", 6)
    ns["FORECAST_PRACTICE_CONCEPTS"] = env_int("FORECAST_PRACTICE_CONCEPTS", 3)
    #: Write practice questions with the model (off: the past questions themselves).
    ns["FORECAST_LLM_PRACTICE"] = env_bool("FORECAST_LLM_PRACTICE", True)
    #: Weight of the forecast in the exam-prep plan (x the concept's normalised risk).
    ns["FORECAST_PLAN_WEIGHT"] = env_float("FORECAST_PLAN_WEIGHT", 4.0)

    ns["REST_FRAMEWORK"]["DEFAULT_THROTTLE_RATES"].update(
        {
            "past_paper_upload": f"{env_int('RATE_LIMIT_PAST_PAPER_UPLOAD', 30)}/hour",
            # A practice set may call the model once (and counts as a generation).
            "forecast_practice": f"{env_int('RATE_LIMIT_FORECAST_PRACTICE', 30)}/hour",
        }
    )
