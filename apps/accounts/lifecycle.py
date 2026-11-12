"""Account lifecycle: signing out everywhere, password resets, deletion."""

from __future__ import annotations

import logging

from django.contrib.auth import SESSION_KEY, get_user_model, update_session_auth_hash
from django.db import models, transaction
from django.db.models import F
from django.db.models.deletion import Collector

from apps.api.models import ApiToken

from .forms import SpaPasswordResetForm
from .services import record_email_verification

logger = logging.getLogger("studymate.accounts")

User = get_user_model()


def sign_out_everywhere(user, request=None) -> int:
    """End every session of ``user`` except, optionally, the current one.

    Every API token is revoked and the session epoch is raised, which
    invalidates every browser session (see ``User._get_session_auth_hash``).
    When ``request`` is the user's own session it is rotated onto the new
    epoch, so the device that asked stays signed in under a fresh key.

    Returns:
        The number of API tokens that were revoked.
    """
    revoked = ApiToken.revoke_all(user)
    User._default_manager.filter(pk=user.pk).update(session_epoch=F("session_epoch") + 1)
    user.refresh_from_db(fields=["session_epoch"])

    if request is not None:
        django_request = getattr(request, "_request", request)
        session = getattr(django_request, "session", None)
        if session is not None and str(session.get(SESSION_KEY, "")) == str(user.pk):
            update_session_auth_hash(django_request, user)
    return revoked


def request_password_reset(identifier: str, request) -> None:
    """Mail a reset link to the account ``identifier`` names, if there is one.

    The caller answers the same way whether or not a mail went out, so the
    endpoint cannot be used to find out who has an account.
    """
    form = SpaPasswordResetForm(data={"email": identifier}, request=request)
    if not form.is_valid():
        return
    try:
        form.save(
            request=request,
            use_https=request.is_secure(),
            subject_template_name="registration/password_reset_subject.txt",
            email_template_name="registration/password_reset_email.html",
        )
    except Exception:  # noqa: BLE001 - a mail outage must not change the answer
        logger.exception("Could not send a password-reset email")


def complete_password_reset(user, new_password: str) -> None:
    """Set the new password and end every existing session of the account.

    The link came out of the account's mailbox, so following it also proves
    the address; a lockout from failed sign-ins is lifted as well.
    """
    with transaction.atomic():
        user.set_password(new_password)
        user.failed_login_attempts = 0
        user.locked_until = None
        user.save(update_fields=["password", "failed_login_attempts", "locked_until"])
        sign_out_everywhere(user)
    record_email_verification(user)
    logger.info("Password reset completed for user %s", user.pk)


def _stored_files(collector: Collector) -> list[tuple]:
    """``(storage, name)`` of every file owned by a row about to be deleted.

    Documents are skipped: their own ``post_delete`` receivers remove the
    file and the vectors.  Everything else - the avatar, and any file field
    another app adds to a per-user model - is collected here so a deleted
    account leaves no files behind.
    """
    from apps.documents.models import Document

    found = []

    def _scan(model, instances):
        if model is Document:
            return
        fields = [f for f in model._meta.concrete_fields if isinstance(f, models.FileField)]
        for instance in instances if fields else ():
            for field in fields:
                value = getattr(instance, field.attname)
                if value:
                    found.append((field.storage, str(value)))

    for model, instances in collector.data.items():
        _scan(model, instances)
    for queryset in collector.fast_deletes:
        _scan(queryset.model, queryset.iterator())
    return found


def _remove_vectors(course_ids: list[str], document_ids: list[str]) -> None:
    """Remove the search vectors of deleted courses and documents.

    Vectors carry the course and document id in their metadata, so they are
    removed by id; the ids are captured before the rows go, because a
    deleted instance no longer has a primary key.
    """
    from apps.ai_engine.vector_store import VectorStore

    store = VectorStore()
    for method, ids in ((store.delete_course, course_ids), (store.delete_document, document_ids)):
        for pk in ids:
            try:
                method(pk)
            except Exception as exc:  # noqa: BLE001 - the periodic cleanup catches stragglers
                logger.warning("Could not remove vectors for %s: %s", pk, exc)


def delete_account(user) -> dict[str, int]:
    """Delete ``user`` and everything they own.

    The database cascades remove the rows.  Once the transaction has
    committed, the uploaded files (via the documents app's ``post_delete``
    receivers), every other stored file and the search vectors are removed.

    Returns:
        How many rows of each model were deleted.
    """
    from apps.courses.models import Course
    from apps.documents.models import Document

    user_pk = user.pk
    with transaction.atomic():
        # A fresh copy: the caller's instance may be stale (e.g. the avatar).
        user = User._default_manager.select_for_update().get(pk=user_pk)
        course_ids = [str(pk) for pk in Course.objects.filter(owner=user).values_list("pk", flat=True)]
        document_ids = [
            str(pk) for pk in Document.objects.filter(owner=user).values_list("pk", flat=True)
        ]
        collector = Collector(using=User._default_manager.db)
        collector.collect([user])
        files = _stored_files(collector)
        _total, per_model = collector.delete()

        def _cleanup():
            for storage, name in files:
                try:
                    storage.delete(name)
                except Exception as exc:  # noqa: BLE001 - one bad file must not stop the rest
                    logger.warning("Could not delete stored file %s: %s", name, exc)
            if course_ids or document_ids:
                _remove_vectors(course_ids, document_ids)

        transaction.on_commit(_cleanup)

    logger.info("Deleted account %s (%s)", user_pk, per_model)
    return per_model
