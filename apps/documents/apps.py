from django.apps import AppConfig


class DocumentsConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.documents"
    verbose_name = "Documents"

    def ready(self) -> None:
        # Registers the ``post_delete`` receiver that removes the uploaded
        # file when its document row is deleted.
        from . import signals  # noqa: F401

