from django.apps import AppConfig


class CoreConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.core"
    verbose_name = "Core"

    def ready(self):
        # Signal wiring only.  Startup must never touch the database:
        # migrations are an explicit deploy step (the container entrypoint,
        # or ``python run.py`` in development), and accounts are never
        # created implicitly.
        from . import cache_signals  # noqa: F401
