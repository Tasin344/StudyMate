"""A downloadable copy of everything StudyMate stores about one account.

The archive is a ZIP that is produced while it is being sent: rows are
written table by table and files are copied in small blocks, so neither
the whole archive nor any single upload is ever held in memory.

Which tables belong to an account is worked out from the models instead
of being listed by hand, so models that are added later are exported too:

* a *root* model has a foreign key named ``user`` or ``owner`` to the user
  model, and its rows are the ones that key points at the account;
* a *child* model has no such key but cascades from a model that is
  already exported (chat message -> chat session, quiz question -> quiz),
  and its rows are the ones whose parent belongs to the account.

Credentials (API token hashes, passwords, push secrets) and derived search
indexes are left out.
"""

from __future__ import annotations

import json
import logging
import os
import re
import zipfile
from collections.abc import Iterator
from dataclasses import dataclass

from django.apps import apps
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.serializers.json import DjangoJSONEncoder
from django.db import models
from django.utils import timezone
from django.utils.text import get_valid_filename

from .services import is_email_verified

logger = logging.getLogger("studymate.accounts")

#: Names of the foreign keys that make a model "owned by" a user.
OWNER_FIELDS = ("user", "owner")

#: Tables that are never exported: secrets, and indexes derived from the
#: uploaded files (the files themselves are in the archive).
EXCLUDED_MODELS = {"api.apitoken", "documents.chunk", "documents.documentpage"}

#: Column names that hold secrets.  Matched against every exported field.
SENSITIVE_FIELD = re.compile(
    r"(password|secret|key_hash|(^|_)hash$|(^|_)token$|p256dh|^auth$|api_key)"
)

#: Bytes copied from a stored file per read.
COPY_BLOCK = 64 * 1024


@dataclass(frozen=True)
class ExportTable:
    """One exported table and how its rows are found."""

    model: type[models.Model]
    lookup: str  # e.g. "user" or "session__user"

    @property
    def label(self) -> str:
        return self.model._meta.label_lower

    @property
    def arcname(self) -> str:
        meta = self.model._meta
        return f"data/{meta.app_label}/{meta.model_name}.json"

    def queryset(self, user):
        return self.model._default_manager.filter(**{self.lookup: user}).order_by("pk")


def _project_models() -> list[type[models.Model]]:
    root = os.path.join(str(settings.BASE_DIR), "apps")
    return [
        model
        for model in apps.get_models()
        if os.path.abspath(model._meta.app_config.path).startswith(os.path.abspath(root))
    ]


def export_tables() -> list[ExportTable]:
    """Every per-user table, roots first, then their cascading children."""
    user_model = get_user_model()
    candidates = [
        m
        for m in _project_models()
        if m is not user_model and m._meta.label_lower not in EXCLUDED_MODELS
    ]

    tables: dict[type[models.Model], ExportTable] = {}
    for model in candidates:
        for field in model._meta.concrete_fields:
            if (
                field.is_relation
                and (field.many_to_one or field.one_to_one)  # one-to-one: per-user settings rows
                and field.name in OWNER_FIELDS
                and field.related_model is user_model
            ):
                tables[model] = ExportTable(model, field.name)
                break

    # Children: follow cascading foreign keys until nothing new turns up.
    changed = True
    while changed:
        changed = False
        for model in candidates:
            if model in tables:
                continue
            for field in model._meta.concrete_fields:
                parent = tables.get(field.related_model) if field.is_relation else None
                if (
                    parent is not None
                    and field.many_to_one
                    and field.remote_field.on_delete is models.CASCADE
                ):
                    tables[model] = ExportTable(model, f"{field.name}__{parent.lookup}")
                    changed = True
                    break
    return list(tables.values())


def _exported_fields(model) -> list:
    return [f for f in model._meta.concrete_fields if not SENSITIVE_FIELD.search(f.name)]


def serialize_row(instance, fields) -> dict:
    """A JSON-ready dict of one row (foreign keys as ids, files as names)."""
    row = {}
    for field in fields:
        if field.is_relation:
            row[field.attname] = getattr(instance, field.attname)
        elif isinstance(field, models.FileField):
            value = getattr(instance, field.attname)
            row[field.name] = value.name if value else None
        else:
            row[field.name] = field.value_from_object(instance)
    return row


def _dump(value) -> bytes:
    return json.dumps(value, cls=DjangoJSONEncoder, ensure_ascii=False, indent=2).encode("utf-8")


def profile_payload(user) -> dict:
    data = serialize_row(user, _exported_fields(get_user_model()))
    for name in ("groups", "user_permissions"):
        data.pop(name, None)
    data["email_verified"] = is_email_verified(user)
    return data


def _entry(name: str, moment=None) -> zipfile.ZipInfo:
    """An archive entry stamped with ``moment`` (default: now) and compressed."""
    info = zipfile.ZipInfo(name, date_time=timezone.localtime(moment).timetuple()[:6])
    info.compress_type = zipfile.ZIP_DEFLATED
    return info


def document_arcname(document) -> str:
    original = os.path.basename(document.original_filename or "") or os.path.basename(
        document.file.name or ""
    )
    safe = get_valid_filename(original) or "document"
    return f"documents/{document.pk}/{safe}"


class _Sink:
    """A write-only, unseekable buffer that ``zipfile`` streams into."""

    def __init__(self):
        self._buffer = bytearray()
        self._position = 0

    def write(self, data) -> int:
        self._buffer += data
        self._position += len(data)
        return len(data)

    def tell(self) -> int:
        return self._position

    def flush(self) -> None:
        pass

    def close(self) -> None:
        pass

    def take(self) -> bytes:
        data = bytes(self._buffer)
        self._buffer.clear()
        return data


README = """StudyMate - a copy of your data
================================

Account:   {username}
Exported:  {exported_at}

This archive holds everything StudyMate stores about your account.

  profile.json                  your profile and account settings
  data/<app>/<table>.json       one file per kind of record, for example
                                  data/courses/course.json        courses
                                  data/documents/document.json    upload details
                                  data/chat/chatsession.json      tutor chats
                                  data/chat/message.json          chat messages
                                  data/chat/citation.json         answer sources
                                  data/quizzes/quiz.json, question.json, quizattempt.json
                                  data/quizzes/flashcarddeck.json, flashcard.json
                                    (flashcards include their review schedule)
                                  data/ai_engine/note.json        notes
                                  data/planner/...                deadlines, assignments, sessions
  documents/<id>/<file>         the original files you uploaded
  profile/                      your profile picture, if you set one

Records refer to each other by id: a message's "session_id" is the "id"
of a chat session, a document's "course_id" is the "id" of a course.
Dates are ISO 8601 in UTC.

Not included: sign-in tokens and passwords (secrets), and the search index
built from your files (it can be rebuilt from the files themselves).

Files in this archive:
{contents}
"""


def iter_export(user) -> Iterator[bytes]:
    """Yield the ZIP archive of ``user``'s data in pieces."""
    sink = _Sink()
    contents: list[str] = []
    missing: list[str] = []

    with zipfile.ZipFile(sink, mode="w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("profile.json", _dump(profile_payload(user)))
        contents.append("profile.json")
        yield sink.take()

        if user.avatar:
            name = f"profile/{get_valid_filename(os.path.basename(user.avatar.name)) or 'avatar'}"
            ok = yield from _stream_file(archive, user.avatar, _entry(name), sink)
            (contents if ok else missing).append(name)

        for table in export_tables():
            fields = _exported_fields(table.model)
            count = 0
            with archive.open(_entry(table.arcname), mode="w", force_zip64=True) as out:
                out.write(b"[")
                for instance in table.queryset(user).iterator(chunk_size=500):
                    out.write((b",\n" if count else b"\n") + _dump(serialize_row(instance, fields)))
                    count += 1
                    if count % 200 == 0:
                        yield sink.take()
                out.write(b"\n]\n")
            contents.append(f"{table.arcname} ({count} record{'s' if count != 1 else ''})")
            yield sink.take()

        from apps.documents.models import Document

        for document in Document.objects.filter(owner=user).order_by("created_at").iterator():
            if not document.file:
                continue
            name = document_arcname(document)
            ok = yield from _stream_file(archive, document.file, _entry(name, document.created_at), sink)
            (contents if ok else missing).append(name)

        if missing:
            archive.writestr(
                "MISSING_FILES.txt",
                "These files are recorded but could not be read from storage:\n"
                + "\n".join(missing)
                + "\n",
            )
        archive.writestr(
            "README.txt",
            README.format(
                username=user.username,
                exported_at=timezone.now().isoformat(timespec="seconds"),
                contents="\n".join(f"  {line}" for line in contents),
            ),
        )
    yield sink.take()


def _stream_file(archive, fieldfile, entry: zipfile.ZipInfo, sink):
    """Copy a stored file into the archive, yielding as blocks are written.

    Returns True when the file was copied, False when it could not be read
    (a half-written entry is never left behind for a file that is missing).
    """
    try:
        source = fieldfile.storage.open(fieldfile.name, "rb")
    except Exception as exc:  # noqa: BLE001 - one missing file must not end the export
        logger.warning("Export: could not open %s: %s", fieldfile.name, exc)
        return False
    with source, archive.open(entry, mode="w", force_zip64=True) as out:
        while block := source.read(COPY_BLOCK):
            out.write(block)
            yield sink.take()
    return True

