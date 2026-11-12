"""Settings for: Notifications: reminders, email digests, web push.

``apply(ns)`` receives the namespace of ``studymate.settings`` and may add or
change settings in it, e.g. ``ns["INSTALLED_APPS"].append("apps.x")`` or
``ns["MY_SETTING"] = ns["env_int"]("MY_SETTING", 10)``.  The helpers
``env_bool``, ``env_int`` and ``env_float`` are available in ``ns``.
"""

import os


def apply(ns: dict) -> None:
    env_int = ns["env_int"]

    ns["INSTALLED_APPS"].append("apps.notifications")

    # -- web push (VAPID); ``manage.py generate_vapid_keys --write-env`` ----
    #: Both keys are base64url strings; push is disabled while either is empty.
    ns["VAPID_PUBLIC_KEY"] = os.getenv("VAPID_PUBLIC_KEY", "").strip()
    ns["VAPID_PRIVATE_KEY"] = os.getenv("VAPID_PRIVATE_KEY", "").strip()
    #: Contact the push services can reach (``mailto:`` or ``https:``).
    ns["VAPID_SUBJECT"] = (
        os.getenv("VAPID_SUBJECT", "").strip() or f"mailto:{ns['DEFAULT_FROM_EMAIL']}"
    )
    #: A device is dropped after this many consecutive failed deliveries.
    ns["NOTIFICATIONS_PUSH_MAX_FAILURES"] = env_int("NOTIFICATIONS_PUSH_MAX_FAILURES", 5)
    ns["NOTIFICATIONS_PUSH_TIMEOUT"] = env_int("NOTIFICATIONS_PUSH_TIMEOUT", 10)
    #: The server POSTs to subscription endpoints, so only these push
    #: services (host or parent domain) are accepted; empty allows any
    #: https host name (never an IP address or localhost).
    ns["NOTIFICATIONS_PUSH_ALLOWED_HOSTS"] = [
        h.strip().lower()
        for h in os.getenv(
            "NOTIFICATIONS_PUSH_ALLOWED_HOSTS",
            "fcm.googleapis.com,android.googleapis.com,push.services.mozilla.com,"
            "notify.windows.com,push.apple.com",
        ).split(",")
        if h.strip()
    ]
    #: At most this many push devices per account (oldest are dropped).
    ns["NOTIFICATIONS_PUSH_MAX_DEVICES"] = env_int("NOTIFICATIONS_PUSH_MAX_DEVICES", 10)

    # -- schedule (all local to the user's timezone) -------------------------
    #: The daily review nudge goes out from this hour ...
    ns["NOTIFICATIONS_REVIEW_HOUR"] = env_int("NOTIFICATIONS_REVIEW_HOUR", 8)
    #: ... until this many hours later (a missed run still catches up).
    ns["NOTIFICATIONS_REVIEW_WINDOW_HOURS"] = env_int("NOTIFICATIONS_REVIEW_WINDOW_HOURS", 4)
    #: Weekly digest: weekday (Monday=0 ... Sunday=6) and hour, until midnight.
    ns["NOTIFICATIONS_WEEKLY_WEEKDAY"] = env_int("NOTIFICATIONS_WEEKLY_WEEKDAY", 6)
    ns["NOTIFICATIONS_WEEKLY_HOUR"] = env_int("NOTIFICATIONS_WEEKLY_HOUR", 18)
    #: Read notifications older than this many days are deleted (0 keeps them).
    ns["NOTIFICATIONS_RETENTION_DAYS"] = env_int("NOTIFICATIONS_RETENTION_DAYS", 90)

    # -- rate limits -----------------------------------------------------------
    ns["REST_FRAMEWORK"]["DEFAULT_THROTTLE_RATES"].update(
        {
            # The bell polls once a minute per open tab; keep it off the
            # shared "default" bucket.
            "notifications": f"{env_int('RATE_LIMIT_NOTIFICATIONS', 1200)}/hour",
            "notifications_test": f"{env_int('RATE_LIMIT_NOTIFICATIONS_TEST', 5)}/hour",
            "notifications_push": f"{env_int('RATE_LIMIT_NOTIFICATIONS_PUSH', 30)}/hour",
            "notifications_unsubscribe": f"{env_int('RATE_LIMIT_NOTIFICATIONS_UNSUBSCRIBE', 30)}/hour",
        }
    )

    # -- Celery beat -------------------------------------------------------------
    from celery.schedules import crontab

    beat = ns.setdefault("CELERY_BEAT_SCHEDULE", {})
    beat.update(
        {
            "notifications-deadline-reminders": {
                "task": "notifications.send_deadline_reminders",
                "schedule": crontab(minute="*/10"),
            },
            "notifications-review-nudges": {
                "task": "notifications.send_review_nudges",
                "schedule": crontab(minute=2),
            },
            "notifications-weekly-digests": {
                "task": "notifications.send_weekly_digests",
                "schedule": crontab(minute=7),
            },
            "notifications-deferred": {
                "task": "notifications.deliver_deferred",
                "schedule": crontab(minute="*/10"),
            },
            "notifications-prune": {
                "task": "notifications.prune",
                "schedule": crontab(hour=3, minute=30),
            },
        }
    )
