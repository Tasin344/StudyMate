"""Settings for: Learning: question types, AI grading, sharing, study groups, PDF reader, offline review.

``apply(ns)`` receives the namespace of ``studymate.settings`` and may add or
change settings in it, e.g. ``ns["INSTALLED_APPS"].append("apps.x")`` or
``ns["MY_SETTING"] = ns["env_int"]("MY_SETTING", 10)``.  The helpers
``env_bool``, ``env_int`` and ``env_float`` are available in ``ns``.
"""


def apply(ns: dict) -> None:
    env_bool = ns["env_bool"]
    env_int = ns["env_int"]
    env_float = ns["env_float"]

    # -- question types ---------------------------------------------------
    #: Share of true/false questions in a generated quiz (0 disables them).
    ns["QUIZ_TRUE_FALSE_RATIO"] = env_float("QUIZ_TRUE_FALSE_RATIO", 0.2)
    #: Most short-answer questions per generated quiz (0 disables them).
    ns["QUIZ_MAX_SHORT_ANSWERS"] = env_int("QUIZ_MAX_SHORT_ANSWERS", 2)
    #: Quizzes smaller than this stay multiple choice only.
    ns["QUIZ_MIXED_TYPES_MIN_COUNT"] = env_int("QUIZ_MIXED_TYPES_MIN_COUNT", 4)

    # -- short-answer grading ---------------------------------------------
    #: Grade short answers with the model (falls back to key-phrase matching).
    ns["QUIZ_AI_GRADING"] = env_bool("QUIZ_AI_GRADING", True)
    #: Score (0..1) at which a short answer counts as correct.
    ns["QUIZ_SHORT_ANSWER_PASS_SCORE"] = env_float("QUIZ_SHORT_ANSWER_PASS_SCORE", 0.7)
    #: Longest short answer accepted, in characters.
    ns["QUIZ_SHORT_ANSWER_MAX_CHARS"] = env_int("QUIZ_SHORT_ANSWER_MAX_CHARS", 2000)

    # -- practice my mistakes ---------------------------------------------
    ns["PRACTICE_MISTAKES_DEFAULT"] = env_int("PRACTICE_MISTAKES_DEFAULT", 10)
    ns["PRACTICE_MISTAKES_MAX"] = env_int("PRACTICE_MISTAKES_MAX", 30)

    # -- sharing / study groups -------------------------------------------
    #: Days a new share link stays valid when the owner sets no expiry (0 = never expires).
    ns["SHARE_LINK_DEFAULT_DAYS"] = env_int("SHARE_LINK_DEFAULT_DAYS", 0)
    ns["SHARE_LINK_MAX_DAYS"] = env_int("SHARE_LINK_MAX_DAYS", 365)
    #: Largest deck or quiz that may be imported from a share.
    ns["SHARE_IMPORT_MAX_ITEMS"] = env_int("SHARE_IMPORT_MAX_ITEMS", 500)
    ns["STUDY_GROUP_MAX_MEMBERS"] = env_int("STUDY_GROUP_MAX_MEMBERS", 50)
    ns["STUDY_GROUPS_PER_USER"] = env_int("STUDY_GROUPS_PER_USER", 20)

    # -- offline flashcard review -----------------------------------------
    #: Most queued offline reviews accepted in one sync request.
    ns["OFFLINE_REVIEW_SYNC_MAX"] = env_int("OFFLINE_REVIEW_SYNC_MAX", 200)
    #: Days a review receipt (offline replay id) is kept; pruned daily.
    ns["REVIEW_RECEIPT_RETENTION_DAYS"] = max(1, env_int("REVIEW_RECEIPT_RETENTION_DAYS", 30))

    # -- learner model (concept map + knowledge tracing) -------------------
    ns["INSTALLED_APPS"].append("apps.learner")
    #: Most concepts kept in one course's concept map.
    ns["LEARNER_MAX_CONCEPTS"] = env_int("LEARNER_MAX_CONCEPTS", 40)
    #: Extract concepts with the language model when one is configured.
    ns["LEARNER_LLM_EXTRACTION"] = env_bool("LEARNER_LLM_EXTRACTION", True)
    #: Characters of a document sent to the model for concept extraction.
    ns["LEARNER_LLM_MAX_CHARS"] = env_int("LEARNER_LLM_MAX_CHARS", 14000)
    #: Bayesian Knowledge Tracing defaults (Corbett & Anderson style values).
    ns["LEARNER_BKT_P_INIT"] = env_float("LEARNER_BKT_P_INIT", 0.2)
    ns["LEARNER_BKT_P_LEARN"] = env_float("LEARNER_BKT_P_LEARN", 0.15)
    ns["LEARNER_BKT_P_GUESS"] = env_float("LEARNER_BKT_P_GUESS", 0.2)
    ns["LEARNER_BKT_P_SLIP"] = env_float("LEARNER_BKT_P_SLIP", 0.1)
    #: A course's parameters are fitted once it has this many observations (0 disables fitting).
    ns["LEARNER_FIT_MIN_OBSERVATIONS"] = env_int("LEARNER_FIT_MIN_OBSERVATIONS", 150)
    #: Weight of a tutor hint request as (negative) evidence.
    ns["LEARNER_HINT_WEIGHT"] = env_float("LEARNER_HINT_WEIGHT", 0.25)
    #: Questions in a repair session's quiz.
    ns["LEARNER_REPAIR_QUESTIONS"] = env_int("LEARNER_REPAIR_QUESTIONS", 5)
    #: Questions in the 3-minute check of a new course (one per main topic).
    ns["DIAGNOSTIC_QUESTIONS"] = min(12, max(3, env_int("DIAGNOSTIC_QUESTIONS", 8)))
    #: Answer marking: photos per answer, size of each, the marks of an own question by default.
    ns["MARKING_MAX_PHOTOS"] = min(8, max(1, env_int("MARKING_MAX_PHOTOS", 4)))
    ns["MARKING_MAX_PHOTO_MB"] = min(20, max(1, env_int("MARKING_MAX_PHOTO_MB", 8)))
    #: Class mode: members per shared course.
    ns["CLASS_MAX_MEMBERS"] = min(1000, max(2, env_int("CLASS_MAX_MEMBERS", 200)))
    #: The public landing page's example card shows this demo account's real forecast ("" = none).
    import os

    ns["LANDING_EXAMPLE_USER"] = (os.environ.get("LANDING_EXAMPLE_USER") or "").strip()
    ns["MARKING_DEFAULT_MARKS"] = min(100, max(1, env_int("MARKING_DEFAULT_MARKS", 10)))
    #: Without a Celery broker, build concept maps in a background thread (inline in tests).
    ns["LEARNER_BUILD_IN_THREAD"] = not ns.get("CHROMA_IS_TEST_STORE", False)

    from celery.schedules import crontab

    ns.setdefault("CELERY_BEAT_SCHEDULE", {})["quizzes-prune-review-receipts"] = {
        "task": "quizzes.prune_review_receipts",
        "schedule": crontab(hour=3, minute=45),
    }

    ns["REST_FRAMEWORK"]["DEFAULT_THROTTLE_RATES"].update(
        {
            # Submitting a quiz may call the AI grader.
            "quiz_submit": f"{env_int('RATE_LIMIT_QUIZ_SUBMIT', 120)}/hour",
            # Practice-my-mistakes builds a quiz without the model.
            "practice_mistakes": f"{env_int('RATE_LIMIT_PRACTICE_MISTAKES', 60)}/hour",
            # Creating, revoking and importing shares.
            "share_write": f"{env_int('RATE_LIMIT_SHARE_WRITE', 120)}/hour",
            # Public share preview, per client address.
            "share_preview": f"{env_int('RATE_LIMIT_SHARE_PREVIEW', 300)}/hour",
            # Study group writes; joining by code is limited harder (guessing).
            "study_groups": f"{env_int('RATE_LIMIT_STUDY_GROUPS', 300)}/hour",
            "study_group_join": f"{env_int('RATE_LIMIT_STUDY_GROUP_JOIN', 30)}/hour",
            # Joining a shared course by code (class mode): limited hard against guessing codes.
            "class_join": f"{env_int('RATE_LIMIT_CLASS_JOIN', 20)}/hour",
            # Card reviews: one request per card, plus offline syncs.
            "flashcard_review": f"{env_int('RATE_LIMIT_FLASHCARD_REVIEW', 2000)}/hour",
            # Rebuilding a concept map may call the model once per document.
            "learner_rebuild": f"{env_int('RATE_LIMIT_LEARNER_REBUILD', 10)}/hour",
            # Starting a repair session may generate a short quiz.
            "learner_repair": f"{env_int('RATE_LIMIT_LEARNER_REPAIR', 60)}/hour",
        }
    )

    # Teach-back mode keeps its own settings (studymate/settings_parts/teachback.py).
    from . import teachback

    teachback.apply(ns)

    # The past-paper exam forecast keeps its own settings (studymate/settings_parts/forecast.py).
    from . import forecast

    forecast.apply(ns)

    # The tutor's answers from the web keep their own settings (studymate/settings_parts/web.py).
    from . import web

    web.apply(ns)

    # The viva simulator keeps its own settings (studymate/settings_parts/viva.py).
    from . import viva

    viva.apply(ns)
