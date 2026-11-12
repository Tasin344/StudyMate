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
            # Card reviews: one request per card, plus offline syncs.
            "flashcard_review": f"{env_int('RATE_LIMIT_FLASHCARD_REVIEW', 2000)}/hour",
        }
    )
