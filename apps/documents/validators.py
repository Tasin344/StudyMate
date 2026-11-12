"""Upload validation.

Files are validated before they are ever written to disk: extension, size and
magic-byte signature.  The signature check is what stops a renamed executable
from passing as a PDF.
"""

from __future__ import annotations

import os
from dataclasses import dataclass

from django.conf import settings


class UploadValidationError(Exception):
    """Raised when an uploaded file is not acceptable.

    ``code`` is the machine-readable error code the API returns.
    """

    def __init__(self, message: str = "", code: str = "invalid_upload"):
        super().__init__(message)
        self.code = code


@dataclass
class ValidatedUpload:
    """The outcome of a successful validation."""

    file_type: str
    extension: str
    size: int
    safe_name: str


#: Magic-byte signatures for each supported format.  A file must start with
#: one of these to be accepted.
_SIGNATURES: dict[str, tuple[bytes, ...]] = {
    "pdf": (b"%PDF-",),
    "docx": (b"PK\x03\x04",),  # OOXML is a zip container
    "pptx": (b"PK\x03\x04",),
    # TXT has no signature; it is validated as decodable text instead.
    "txt": (),
}

#: Files that are zip containers must also contain the right part.
_ZIP_PART_REQUIREMENTS: dict[str, str] = {
    "docx": "word/",
    "pptx": "ppt/",
}

#: Characters stripped from an uploaded filename.
_UNSAFE_CHARS = '<>:"/\\|?*\x00'


def sanitize_filename(name: str) -> str:
    """Make a filename safe to store on disk.

    Path separators are removed so a filename can never escape the upload
    directory, and the result is capped in length.
    """
    if not name:
        return "upload"

    name = os.path.basename(name.strip().replace("\\", "/"))
    name = "".join(ch for ch in name if ch not in _UNSAFE_CHARS).strip()
    name = name.lstrip(".") or "upload"
    return name[:180]


def validate_extension(filename: str) -> str:
    """Return the validated file type for a filename.

    Raises:
        UploadValidationError: when the extension is not supported.
    """
    _, extension = os.path.splitext(filename or "")
    extension = extension.lower().lstrip(".")

    # The setting may be written with or without a leading dot.
    allowed = {
        str(item).lower().lstrip(".")
        for item in settings.ALLOWED_UPLOAD_EXTENSIONS
    }
    if extension not in allowed:
        raise UploadValidationError(
            f"Unsupported file type. Allowed types: {', '.join(sorted(allowed))}."
        )
    return extension


def validate_size(size: int) -> None:
    """Reject files above the configured size limit.

    Raises:
        UploadValidationError: when the file is too large.
    """
    if size <= 0:
        raise UploadValidationError("The uploaded file is empty.")
    if size > settings.MAX_UPLOAD_BYTES:
        raise UploadValidationError(
            f"The file is larger than the {settings.MAX_UPLOAD_MB} MB limit."
        )


def validate_signature(path, file_type: str) -> None:
    """Check that the file's contents match its extension.

    ``path`` may be either a filesystem path or a file-like object opened in
    binary mode, which is what the upload view uses when talking to a storage
    backend that has no local filesystem path.

    Raises:
        UploadValidationError: when the file is not what it claims to be.
    """
    signatures = _SIGNATURES.get(file_type, ())

    import zipfile

    def _open():
        if hasattr(path, "read") and hasattr(path, "seek"):
            path.seek(0)
            return path, False
        handle = open(path, "rb")
        return handle, True

    if not signatures:
        # Plain text: confirm it decodes as text and contains no NUL bytes.
        handle, should_close = _open()
        try:
            head = handle.read(4096)
        except OSError as exc:
            if should_close:
                handle.close()
            raise UploadValidationError(f"The file could not be read: {exc}") from exc
        if should_close:
            handle.close()
        if hasattr(path, "seek"):
            path.seek(0)

        if b"\x00" in head:
            raise UploadValidationError(
                "This does not look like a plain text file."
            )
        try:
            head.decode("utf-8")
        except UnicodeDecodeError:
            try:
                head.decode("cp1252")
            except UnicodeDecodeError as exc:
                raise UploadValidationError(
                    "This does not look like a plain text file."
                ) from exc
        return

    handle, should_close = _open()
    try:
        head = handle.read(8)
    except OSError as exc:
        if should_close:
            handle.close()
        raise UploadValidationError(f"The file could not be read: {exc}") from exc

    if not any(head.startswith(signature) for signature in signatures):
        if should_close:
            handle.close()
        raise UploadValidationError(
            f"The file contents do not match a {file_type.upper()} file."
        )

    required_part = _ZIP_PART_REQUIREMENTS.get(file_type)
    if required_part:
        try:
            handle.seek(0)
            with zipfile.ZipFile(handle) as archive:
                names = archive.namelist()
        except (zipfile.BadZipFile, OSError) as exc:
            if should_close:
                handle.close()
            raise UploadValidationError(
                f"The file is not a valid {file_type.upper()} document."
            ) from exc
        if not any(name.startswith(required_part) for name in names):
            if should_close:
                handle.close()
            raise UploadValidationError(
                f"The file is not a valid {file_type.upper()} document."
            )
    if should_close:
        handle.close()
    if hasattr(path, "seek"):
        path.seek(0)


def _validate_ooxml_container(path: str, required_part: str, file_type: str) -> None:
    """Confirm an OOXML file really contains the expected part."""
    import zipfile

    try:
        with zipfile.ZipFile(path) as archive:
            names = archive.namelist()
    except zipfile.BadZipFile as exc:
        raise UploadValidationError(
            f"The file is not a valid {file_type.upper()} document."
        ) from exc

    if not any(name.startswith(required_part) for name in names):
        raise UploadValidationError(
            f"The file is not a valid {file_type.upper()} document."
        )


def validate_upload(path: str, filename: str, size: int) -> ValidatedUpload:
    """Run every validation step.

    Args:
        path: the file's location on disk.
        filename: the original client-supplied filename.
        size: the file size in bytes.

    Returns:
        A :class:`ValidatedUpload` describing the accepted file.

    Raises:
        UploadValidationError: when any check fails.
    """
    file_type = validate_extension(filename)
    validate_size(size)
    validate_signature(path, file_type)
    return ValidatedUpload(
        file_type=file_type,
        extension=f".{file_type}",
        size=size,
        safe_name=sanitize_filename(filename),
    )


# --------------------------------------------------------------------------
# Account and course caps
# --------------------------------------------------------------------------
def storage_used_bytes(user) -> int:
    """Total size of the files ``user`` has uploaded, in bytes."""
    from django.db.models import Sum

    from .models import Document

    total = Document.objects.filter(owner=user).aggregate(total=Sum("file_size"))["total"]
    return int(total or 0)


def check_document_caps(user, course, incoming_bytes: int = 0) -> None:
    """Refuse a new document that would break a course or storage cap.

    Checked when a document is created (upload, web clip, YouTube transcript).

    Raises:
        UploadValidationError: with code ``course_document_limit`` or
            ``storage_limit``.
    """
    from .models import Document

    max_documents = settings.MAX_DOCUMENTS_PER_COURSE
    if Document.objects.filter(course=course).count() >= max_documents:
        raise UploadValidationError(
            f"This course already has the maximum of {max_documents} documents. "
            "Delete one you no longer need, or create another course.",
            code="course_document_limit",
        )

    cap_mb = settings.MAX_STORAGE_MB_PER_USER
    used = storage_used_bytes(user)
    if used + max(0, int(incoming_bytes or 0)) > cap_mb * 1024 * 1024:
        used_mb = used / (1024 * 1024)
        raise UploadValidationError(
            f"This upload would go over your {cap_mb} MB storage limit "
            f"({used_mb:.1f} MB used). Delete documents you no longer need to free up space.",
            code="storage_limit",
        )
