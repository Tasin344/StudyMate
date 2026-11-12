"""Infrastructure endpoints: the OpenAPI schema/docs and the public client config."""

from __future__ import annotations

from django.conf import settings
from django.utils.decorators import method_decorator
from django.views.decorators.cache import cache_control
from drf_spectacular.utils import extend_schema, inline_serializer
from drf_spectacular.views import (
    SpectacularAPIView,
    SpectacularRedocView,
    SpectacularSwaggerSplitView,
)
from rest_framework import serializers
from rest_framework.permissions import AllowAny, BasePermission
from rest_framework.response import Response
from rest_framework.views import APIView


class DocsPermission(BasePermission):
    """Open while DEBUG is on, staff only otherwise.

    Checked per request rather than when the URLconf loads, so a test (or a
    deployment toggling DEBUG) gets the behaviour of the current setting.
    """

    message = "The API documentation is only available to staff."

    def has_permission(self, request, view):
        if settings.DEBUG:
            return True
        user = request.user
        return bool(user and user.is_authenticated and user.is_staff)


class _DocsMixin:
    permission_classes = [DocsPermission]
    throttle_classes: list = []


class SchemaView(_DocsMixin, SpectacularAPIView):
    pass


class SwaggerView(_DocsMixin, SpectacularSwaggerSplitView):
    # Swagger UI is initialised from a separate script URL instead of an
    # inline <script>, so the page works under the nonce-based CSP.
    url_name = "api:schema"


class RedocView(_DocsMixin, SpectacularRedocView):
    url_name = "api:schema"


@method_decorator(cache_control(public=True, max_age=300), name="get")
class ClientConfigView(APIView):
    """Public, cacheable runtime configuration for the browser app."""

    authentication_classes: list = []
    permission_classes = [AllowAny]
    throttle_classes: list = []

    @extend_schema(
        summary="Client runtime configuration",
        responses=inline_serializer(
            name="ClientConfig",
            fields={
                "environment": serializers.CharField(),
                "release": serializers.CharField(),
                "sentry_dsn": serializers.CharField(allow_blank=True),
            },
        ),
    )
    def get(self, request):
        return Response(
            {
                "environment": settings.SENTRY_ENVIRONMENT,
                "release": settings.SENTRY_RELEASE,
                "sentry_dsn": settings.SENTRY_FRONTEND_DSN or "",
            }
        )
