"""Which AI model answers right now (for the tutor's model badge)."""

from __future__ import annotations

from django.conf import settings
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from apps.ai_engine.gemini_client import provider_status


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def provider_view(request):
    """The provider and model the next tutor answer will come from.

    ``label`` is a short model name (``nemotron-3-ultra (free)``); ``offline``
    is true when the local fallback (which quotes passages) answers.  No key
    or endpoint detail is exposed.
    """
    status = provider_status()
    return Response({
        "provider": status["provider"],
        "model": "" if status["offline"] else status["model"],
        "label": status["label"],
        "offline": status["offline"],
        # Whether tutor answers are checked sentence by sentence.
        "verification": bool(getattr(settings, "TUTOR_VERIFY_ENABLED", True)),
    })
