"""Shared API permissions.

The rule enforced throughout: a user may only ever see objects they own.
Administrators may see anything.
"""

from __future__ import annotations

from rest_framework import permissions


class IsOwnerOrAdmin(permissions.BasePermission):
    """Allow the owner or an administrator."""

    message = "You do not have permission to access this resource."

    def has_permission(self, request, view):
        return bool(request.user and request.user.is_authenticated)

    def has_object_permission(self, request, view, obj):
        user = request.user
        if not (user and user.is_authenticated):
            return False
        if user.is_admin_role:
            return True
        owner = getattr(obj, "owner", None) or getattr(obj, "user", None)
        return owner is not None and owner == user
