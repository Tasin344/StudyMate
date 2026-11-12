"""Error tracking.

Sentry is optional: without a DSN nothing happens, and without the
package installed the app still starts.  It is set up from the Django
settings, so the same configuration works for the web process and for the
Celery worker.
"""

from __future__ import annotations

import logging

logger = logging.getLogger("studymate.core")

#: Whether the setup has already run in this process.  The web server
#: imports the WSGI application once and then serves many requests, so
#: the check keeps the SDK from being initialised twice.
_initialised = False


def setup_sentry() -> bool:
    """Start Sentry if it is configured.

    Returns:
        True when the SDK was started.
    """
    global _initialised
    if _initialised:
        return True

    try:
        from django.conf import settings
    except Exception:  # noqa: BLE001 - the settings may not be ready
        return False

    dsn = getattr(settings, "SENTRY_DSN", "")
    if not dsn:
        return False

    try:
        import sentry_sdk
        from sentry_sdk.integrations.celery import CeleryIntegration
        from sentry_sdk.integrations.django import DjangoIntegration
    except ImportError:
        logger.warning(
            "SENTRY_DSN is set but sentry-sdk is not installed; "
            "error tracking stays off."
        )
        return False

    sentry_sdk.init(
        dsn=dsn,
        environment=getattr(settings, "SENTRY_ENVIRONMENT", "production"),
        release=getattr(settings, "SENTRY_RELEASE", None) or None,
        traces_sample_rate=getattr(settings, "SENTRY_TRACES_SAMPLE_RATE", 0.0),
        profiles_sample_rate=getattr(settings, "SENTRY_PROFILES_SAMPLE_RATE", 0.0),
        integrations=[DjangoIntegration(), CeleryIntegration()],
        # The tutor handles a student's own material, so nothing about
        # the student is sent to a third party unless it is asked for.
        send_default_pii=False,
        # The logs already carry the request id; letting Sentry see it
        # too is what makes a report findable in the logs.
        before_send=_add_request_id,
    )
    _initialised = True
    logger.info(
        "Sentry is active for environment '%s'.",
        getattr(settings, "SENTRY_ENVIRONMENT", "production"),
    )
    return True


def _add_request_id(event, hint):
    """Put the request id on the event, so a report can be traced."""
    try:
        from .context import get_request_id

        request_id = get_request_id()
        if request_id:
            event.setdefault("tags", {})["request_id"] = request_id
    except Exception:  # noqa: BLE001 - never break error reporting
        pass
    return event
