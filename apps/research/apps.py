from django.apps import AppConfig


class ResearchConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.research"
    verbose_name = "Classmate study"

    def ready(self) -> None:
        from . import signals  # noqa: F401  (connects the exposure-log receivers)
