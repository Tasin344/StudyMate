"""Settings for: Planner: server-side tasks, calendar feed, exam prep plans.

``apply(ns)`` receives the namespace of ``studymate.settings`` and may add or
change settings in it, e.g. ``ns["INSTALLED_APPS"].append("apps.x")`` or
``ns["MY_SETTING"] = ns["env_int"]("MY_SETTING", 10)``.  The helpers
``env_bool``, ``env_int`` and ``env_float`` are available in ``ns``.
"""


def apply(ns: dict) -> None:
    env_int = ns["env_int"]

    ns["REST_FRAMEWORK"]["DEFAULT_THROTTLE_RATES"].update(
        {
            # Board edits: every drag or checkbox is one request.
            "planner": f"{env_int('RATE_LIMIT_PLANNER', 1200)}/hour",
            # Creating / regenerating an exam-prep plan.
            "study_plan_generate": f"{env_int('RATE_LIMIT_STUDY_PLAN', 60)}/hour",
            # Public calendar feed, per client address (calendar apps poll
            # every 15 minutes to a few hours).
            "calendar_feed": f"{env_int('RATE_LIMIT_CALENDAR_FEED', 120)}/hour",
        }
    )
    #: How far back the calendar feed reaches (days); older items are left out.
    ns["CALENDAR_FEED_PAST_DAYS"] = env_int("CALENDAR_FEED_PAST_DAYS", 30)
