import os

from django.core.wsgi import get_wsgi_application

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "studymate.settings")

application = get_wsgi_application()

# Error tracking is started once the settings are available.
from studymate.sentry import setup_sentry  # noqa: E402

setup_sentry()
