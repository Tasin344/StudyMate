"""Settings for: Account lifecycle, privacy, data export, onboarding.

``apply(ns)`` receives the namespace of ``studymate.settings`` and may add or
change settings in it, e.g. ``ns["INSTALLED_APPS"].append("apps.x")`` or
``ns["MY_SETTING"] = ns["env_int"]("MY_SETTING", 10)``.  The helpers
``env_bool``, ``env_int`` and ``env_float`` are available in ``ns``.
"""

import os


def apply(ns: dict) -> None:
    env_int = ns["env_int"]

    #: Public base URL of the site (e.g. ``https://studymate.example``).  Links
    #: in emails point here; when empty they are built from the request, and
    #: mails sent outside a request (the retention job) carry no link.
    ns["SITE_URL"] = os.getenv("SITE_URL", "").strip().rstrip("/")

    # -- retention (see ``manage.py purge_inactive_data``) -----------------
    #: Never-verified accounts that are this old and unused are deleted.
    ns["RETENTION_UNVERIFIED_DAYS"] = env_int("RETENTION_UNVERIFIED_DAYS", 30)
    #: Accounts without any activity for this long are deleted.
    ns["RETENTION_INACTIVE_DAYS"] = env_int("RETENTION_INACTIVE_DAYS", 730)
    #: The owner of an inactive account is warned this many days before.
    ns["RETENTION_WARNING_DAYS"] = env_int("RETENTION_WARNING_DAYS", 30)
    #: Tutor chat messages older than this are deleted (0 keeps them).
    ns["RETENTION_CHAT_DAYS"] = env_int("RETENTION_CHAT_DAYS", 0)

    # -- rate limits -------------------------------------------------------
    ns["REST_FRAMEWORK"]["DEFAULT_THROTTLE_RATES"].update(
        {
            "password_reset_ip": f"{env_int('RATE_LIMIT_PASSWORD_RESET_IP', 20)}/hour",
            "password_reset_account": f"{env_int('RATE_LIMIT_PASSWORD_RESET_ACCOUNT', 5)}/hour",
            "verify_email_resend": f"{env_int('RATE_LIMIT_VERIFY_RESEND', 3)}/hour",
            "account_export": f"{env_int('RATE_LIMIT_ACCOUNT_EXPORT', 3)}/hour",
            "account_delete": f"{env_int('RATE_LIMIT_ACCOUNT_DELETE', 10)}/hour",
            "account_sample": f"{env_int('RATE_LIMIT_SAMPLE_COURSE', 10)}/hour",
        }
    )
