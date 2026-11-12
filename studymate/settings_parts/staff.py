"""Settings for: Admin: Django admin, staff console API, support inbox.

``apply(ns)`` receives the namespace of ``studymate.settings`` and may add or
change settings in it, e.g. ``ns["INSTALLED_APPS"].append("apps.x")`` or
``ns["MY_SETTING"] = ns["env_int"]("MY_SETTING", 10)``.  The helpers
``env_bool``, ``env_int`` and ``env_float`` are available in ``ns``.
"""


def apply(ns: dict) -> None:
    env_int = ns["env_int"]

    if "apps.support" not in ns["INSTALLED_APPS"]:
        ns["INSTALLED_APPS"].append("apps.support")

    rates = ns["REST_FRAMEWORK"].setdefault("DEFAULT_THROTTLE_RATES", {})
    # How many support tickets one account may open per day.
    rates["support"] = f"{env_int('RATE_LIMIT_SUPPORT', 10)}/day"
    # Requests per hour for the staff console API (per staff account).
    rates["staff"] = f"{env_int('RATE_LIMIT_STAFF', 1200)}/hour"

    # A pending/processing document untouched for this long counts as stuck.
    ns["STAFF_STUCK_DOCUMENT_MINUTES"] = env_int("STAFF_STUCK_DOCUMENT_MINUTES", 15)
