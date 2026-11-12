"""Study group endpoints: create, join by invite code, members, shared items and a weekly leaderboard.

Every group endpoint answers 404 to non-members; owner-only actions answer
403 to members.
"""

from __future__ import annotations

from django.db import transaction
from django.db.models import Count
from django.shortcuts import get_object_or_404
from rest_framework import serializers, status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.quizzes.groups import (
    GroupError,
    create_group,
    display_name,
    join_group,
    leaderboard,
    leave_group,
    regenerate_code,
)
from apps.quizzes.models import GroupShare, ShareLink, StudyGroup, StudyGroupMembership
from apps.quizzes.sharing import get_or_create_share, owned_target, target_of
from apps.quizzes.throttles import StudyGroupJoinThrottle, StudyGroupThrottle

from .views_learning import ShareCreateSerializer, error_response


class GroupNameSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=80, trim_whitespace=True)


class JoinSerializer(serializers.Serializer):
    code = serializers.CharField(max_length=32, trim_whitespace=True)


def group_error_response(exc: GroupError) -> Response:
    return error_response(exc.code, exc.message, exc.status)


def membership_or_404(request, pk) -> StudyGroupMembership:
    return get_object_or_404(
        StudyGroupMembership.objects.select_related("group", "group__owner"), group_id=pk, user=request.user
    )


def owner_only() -> Response:
    return error_response("forbidden", "Only the group owner can do that.", status.HTTP_403_FORBIDDEN)


def group_summary(group: StudyGroup, role: str, member_count: int) -> dict:
    return {
        "id": str(group.pk),
        "name": group.name,
        "role": role,
        "is_owner": role == StudyGroupMembership.Role.OWNER,
        "member_count": member_count,
        "created_at": group.created_at,
    }


def share_rows(group: StudyGroup, user) -> list[dict]:
    rows = []
    for gs in group.shares.select_related("share", "shared_by"):
        link = gs.share
        target = target_of(link) if link.is_active else None
        if target is None:
            continue  # revoked, expired or deleted: nothing left to import
        items = target.cards.count() if link.kind == ShareLink.Kind.DECK else target.questions.count()
        rows.append(
            {
                "id": gs.pk,
                "kind": link.kind,
                "title": target.title,
                "item_count": items,
                "token": link.token,
                "shared_by_name": display_name(gs.shared_by),
                "shared_by_me": gs.shared_by_id == user.pk,
                "created_at": gs.created_at,
            }
        )
    return rows


class GroupListView(APIView):
    """GET: your study groups. POST {name}: create one (you become its owner)."""

    permission_classes = [IsAuthenticated]

    def get_throttles(self):
        return [StudyGroupThrottle()] if self.request.method == "POST" else super().get_throttles()

    def get(self, request):
        memberships = (
            StudyGroupMembership.objects.filter(user=request.user)
            .select_related("group")
            .annotate(member_count=Count("group__memberships"))
            .order_by("-group__created_at")
        )
        return Response([group_summary(m.group, m.role, m.member_count) for m in memberships])

    def post(self, request):
        serializer = GroupNameSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            group = create_group(request.user, serializer.validated_data["name"])
        except GroupError as exc:
            return group_error_response(exc)
        return Response(group_summary(group, StudyGroupMembership.Role.OWNER, 1), status=status.HTTP_201_CREATED)


class GroupJoinView(APIView):
    """POST {code}: join a group with its invite code."""

    permission_classes = [IsAuthenticated]
    throttle_classes = [StudyGroupJoinThrottle]

    def post(self, request):
        serializer = JoinSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            group = join_group(request.user, serializer.validated_data["code"])
        except GroupError as exc:
            return group_error_response(exc)
        membership = StudyGroupMembership.objects.get(group=group, user=request.user)
        return Response(group_summary(group, membership.role, group.memberships.count()))


class GroupDetailView(APIView):
    """GET: members, invite code and shared items. PATCH {name} / DELETE: owner only."""

    permission_classes = [IsAuthenticated]

    def get_throttles(self):
        return [StudyGroupThrottle()] if self.request.method != "GET" else super().get_throttles()

    def get(self, request, pk):
        membership = membership_or_404(request, pk)
        group = membership.group
        members = [
            {
                "user_id": str(m.user_id),
                "name": display_name(m.user),
                "role": m.role,
                "joined_at": m.joined_at,
                "is_me": m.user_id == request.user.pk,
            }
            for m in group.memberships.select_related("user").order_by("joined_at", "pk")
        ]
        shares = share_rows(group, request.user)
        body = group_summary(group, membership.role, len(members))
        body.update({"invite_code": group.invite_code, "members": members, "shares": shares})
        return Response(body)

    def patch(self, request, pk):
        membership = membership_or_404(request, pk)
        if membership.role != StudyGroupMembership.Role.OWNER:
            return owner_only()
        serializer = GroupNameSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        group = membership.group
        group.name = serializer.validated_data["name"]
        group.save(update_fields=["name"])
        return Response(group_summary(group, membership.role, group.memberships.count()))

    def delete(self, request, pk):
        membership = membership_or_404(request, pk)
        if membership.role != StudyGroupMembership.Role.OWNER:
            return owner_only()
        membership.group.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class GroupLeaveView(APIView):
    permission_classes = [IsAuthenticated]
    throttle_classes = [StudyGroupThrottle]

    def post(self, request, pk):
        membership = membership_or_404(request, pk)
        leave_group(membership.group, request.user)
        return Response(status=status.HTTP_204_NO_CONTENT)


class GroupRegenerateCodeView(APIView):
    """POST: a new invite code (the old one stops working). Owner only."""

    permission_classes = [IsAuthenticated]
    throttle_classes = [StudyGroupThrottle]

    def post(self, request, pk):
        membership = membership_or_404(request, pk)
        if membership.role != StudyGroupMembership.Role.OWNER:
            return owner_only()
        try:
            code = regenerate_code(membership.group)
        except GroupError as exc:
            return group_error_response(exc)
        return Response({"invite_code": code})


class GroupMemberView(APIView):
    """DELETE: the owner removes a member."""

    permission_classes = [IsAuthenticated]
    throttle_classes = [StudyGroupThrottle]

    def delete(self, request, pk, user_id):
        membership = membership_or_404(request, pk)
        if membership.role != StudyGroupMembership.Role.OWNER:
            return owner_only()
        if str(user_id) == str(request.user.pk):
            return error_response("owner", "Leave the group instead of removing yourself.", status.HTTP_400_BAD_REQUEST)
        removed, _ = StudyGroupMembership.objects.filter(group_id=pk, user_id=user_id).delete()
        if not removed:
            return error_response("not_found", "That person is not in this group.", status.HTTP_404_NOT_FOUND)
        return Response(status=status.HTTP_204_NO_CONTENT)


class GroupSharesView(APIView):
    """POST {kind, id}: share one of your decks or quizzes with the group."""

    permission_classes = [IsAuthenticated]
    throttle_classes = [StudyGroupThrottle]

    def post(self, request, pk):
        membership = membership_or_404(request, pk)
        serializer = ShareCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        target = owned_target(request.user, data["kind"], data["id"])
        if target is None:
            return error_response("not_found", "That item does not exist.", status.HTTP_404_NOT_FOUND)
        with transaction.atomic():
            link, _ = get_or_create_share(request.user, data["kind"], target)
            group_share, created = GroupShare.objects.get_or_create(
                group=membership.group, share=link, defaults={"shared_by": request.user}
            )
        return Response(
            {"id": group_share.pk, "kind": link.kind, "title": target.title, "token": link.token},
            status=status.HTTP_201_CREATED if created else status.HTTP_200_OK,
        )


class GroupShareDetailView(APIView):
    """DELETE: remove a shared item from the group (whoever shared it, or the group owner)."""

    permission_classes = [IsAuthenticated]
    throttle_classes = [StudyGroupThrottle]

    def delete(self, request, pk, share_id):
        membership = membership_or_404(request, pk)
        group_share = get_object_or_404(GroupShare, pk=share_id, group_id=pk)
        if group_share.shared_by_id != request.user.pk and membership.role != StudyGroupMembership.Role.OWNER:
            return error_response("forbidden", "Only whoever shared it or the group owner can remove it.", status.HTTP_403_FORBIDDEN)
        group_share.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class GroupLeaderboardView(APIView):
    """GET: quizzes completed and cards reviewed by each member this week."""

    permission_classes = [IsAuthenticated]

    def get(self, request, pk):
        membership = membership_or_404(request, pk)
        board = leaderboard(membership.group)
        for row in board["rows"]:
            row["is_me"] = row["user_id"] == str(request.user.pk)
        return Response(board)
