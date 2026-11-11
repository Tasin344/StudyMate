"""Settings for: AI quotas, cost accounting, upload caps, prompt-injection guard, shared search index, tutor modes.

``apply(ns)`` receives the namespace of ``studymate.settings`` and may add or
change settings in it, e.g. ``ns["INSTALLED_APPS"].append("apps.x")`` or
``ns["MY_SETTING"] = ns["env_int"]("MY_SETTING", 10)``.  The helpers
``env_bool``, ``env_int`` and ``env_float`` are available in ``ns``.
"""


def apply(ns: dict) -> None:
    pass
