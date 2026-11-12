"""Support inbox endpoints for signed-in users (``/api/support/``)."""

from __future__ import annotations

from django.conf import settings
from rest_framework import generics, status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import UserRateThrottle

from .models import SupportTicket
from .serializers import SupportTicketCreateSerializer, SupportTicketSerializer

USER_AGENT_MAX = SupportTicket._meta.get_field("user_agent").max_length


class SupportTicketRateThrottle(UserRateThrottle):
    """How many tickets one account may open (``RATE_LIMIT_SUPPORT``/day)."""

    scope = "support"

    def get_rate(self):
        rates = getattr(settings, "REST_FRAMEWORK", {}).get("DEFAULT_THROTTLE_RATES", {})
        return rates.get(self.scope) or "10/day"


class SupportTicketListCreateView(generics.ListCreateAPIView):
    """List your own tickets (newest first) or open a new one."""

    permission_classes = [IsAuthenticated]
    filter_backends: list = []

    def get_queryset(self):
        return SupportTicket.objects.filter(user=self.request.user).order_by("-created_at")

    def get_serializer_class(self):
        if self.request.method == "POST":
            return SupportTicketCreateSerializer
        return SupportTicketSerializer

    def get_throttles(self):
        throttles = super().get_throttles()
        if self.request.method == "POST":
            throttles.append(SupportTicketRateThrottle())
        return throttles

    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user_agent = request.META.get("HTTP_USER_AGENT", "")[:USER_AGENT_MAX]
        ticket = serializer.save(user=request.user, user_agent=user_agent)
        return Response(SupportTicketSerializer(ticket).data, status=status.HTTP_201_CREATED)
