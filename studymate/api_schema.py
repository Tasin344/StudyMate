"""OpenAPI schema customisation for drf-spectacular.

Imported by drf-spectacular through ``SPECTACULAR_SETTINGS["PREPROCESSING_HOOKS"]``
before any view is inspected, which also registers the authentication
extension below.
"""

from __future__ import annotations

import uuid

from drf_spectacular.extensions import OpenApiAuthenticationExtension
from drf_spectacular.openapi import AutoSchema
from drf_spectacular.plumbing import build_mock_request
from drf_spectacular.types import OpenApiTypes
from rest_framework.generics import GenericAPIView
from rest_framework.views import APIView

#: The documented prefix.  ``/api/`` serves the same views as an alias.
VERSIONED_PREFIX = "/api/v1/"

#: The pk of the placeholder user the offline generator inspects views as.
_SCHEMA_USER_ID = uuid.UUID(int=0)


def mock_request(method, path, view, original_request, **kwargs):
    """``build_mock_request`` with a signed-in placeholder user.

    ``manage.py spectacular`` has no request, and every ``get_queryset`` in
    the API filters by ``request.user`` (a UUID pk): with an anonymous user
    the queryset cannot even be built, so the generator could not find the
    model behind a viewset and typed every ``{id}`` as a plain string.  The
    placeholder is never saved; querysets are only inspected, not run.
    """
    request = build_mock_request(method, path, view, original_request, **kwargs)
    if not getattr(request.user, "is_authenticated", False):
        from django.contrib.auth import get_user_model

        request.user = get_user_model()(pk=_SCHEMA_USER_ID, username="schema")
    return request


class StudyMateAutoSchema(AutoSchema):
    """AutoSchema that documents serializer-less APIViews as free-form JSON.

    Several function views and viewsets build their JSON by hand.
    drf-spectacular would drop their bodies with an "unable to guess
    serializer" error; documenting them as a JSON object is more useful
    and keeps the generator output readable.  A view that declares
    ``@extend_schema`` still wins, because that annotation is applied before
    this fallback is consulted.
    """

    def _get_serializer(self):
        view = self.view
        if (
            isinstance(view, APIView)
            and not isinstance(view, GenericAPIView)
            and not callable(getattr(view, "get_serializer", None))
            and not callable(getattr(view, "get_serializer_class", None))
            and not hasattr(view, "serializer_class")
        ):
            return OpenApiTypes.OBJECT
        return super()._get_serializer()


def only_versioned_api(endpoints, **_kwargs):
    """Keep ``/api/v1/...`` and drop the unversioned ``/api/`` alias.

    Both prefixes include the same URLconf, so documenting both would list
    every operation twice with clashing operation ids.
    """
    return [endpoint for endpoint in endpoints if endpoint[0].startswith(VERSIONED_PREFIX)]


class ExpiringTokenScheme(OpenApiAuthenticationExtension):
    """``Authorization: Token <key>`` as issued by ``POST /api/v1/auth/login/``."""

    target_class = "apps.api.authentication.ExpiringTokenAuthentication"
    name = "tokenAuth"

    def get_security_definition(self, auto_schema):
        return {
            "type": "apiKey",
            "in": "header",
            "name": "Authorization",
            "description": 'Token authentication: send the header "Authorization: Token <key>".',
        }
