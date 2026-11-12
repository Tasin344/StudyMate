"""Shared Django-admin helpers: CSV export and common mixins."""

from __future__ import annotations

import csv

from django.contrib import admin
from django.http import StreamingHttpResponse
from django.utils import timezone

#: Columns that must never leave the database through an export.
SENSITIVE_FIELDS = {"password", "key_hash", "p256dh", "auth", "token"}


class _Echo:
    """A file-like object whose ``write`` returns the value (for streaming CSV)."""

    def write(self, value):
        return value


def _export_fields(model):
    return [
        f for f in model._meta.concrete_fields
        if f.name not in SENSITIVE_FIELDS and not f.name.endswith("_hash")
    ]


@admin.action(description="Export selected as CSV")
def export_as_csv(modeladmin, request, queryset):
    """Stream the selected rows as CSV (sensitive columns are never included)."""
    fields = _export_fields(queryset.model)
    writer = csv.writer(_Echo())

    def rows():
        yield writer.writerow([f.verbose_name for f in fields])
        for obj in queryset.iterator(chunk_size=500):
            yield writer.writerow([f.value_to_string(obj) for f in fields])

    stamp = timezone.now().strftime("%Y%m%d-%H%M")
    name = f"{queryset.model._meta.model_name}-{stamp}.csv"
    response = StreamingHttpResponse(rows(), content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="{name}"'
    return response


class ReadOnlyAdminMixin:
    """For logs and system records: viewable, never edited by hand."""

    def has_add_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return False
