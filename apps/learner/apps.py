from django.apps import AppConfig


class LearnerConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.learner"
    verbose_name = "Learner model"

    def ready(self) -> None:
        from . import signals  # noqa: F401  (connects the receivers)
