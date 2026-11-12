"""Web clipper: turn a URL into a study document."""

import logging
import os
import re
import time
import urllib
import uuid
from html.parser import HTMLParser
import ipaddress
import socket
from urllib.parse import urlparse
from urllib.request import Request, urlopen

MAX_CLIP_BYTES = 5 * 1024 * 1024
_ALLOWED_CONTENT_TYPES = {"text/html", "application/xhtml+xml", "text/plain"}
logger = logging.getLogger("studymate.documents")


def _ip_is_safe(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    return not (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_reserved
        or ip.is_multicast
        or ip.is_unspecified
    )


def _host_is_safe(host: str) -> bool:
    host = host.strip("[]")
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        try:
            infos = socket.getaddrinfo(host, None)
        except socket.gaierror:
            return False
        if not infos:
            return False
        for info in infos:
            try:
                ip = ipaddress.ip_address(info[4][0])
            except ValueError:
                return False
            if not _ip_is_safe(ip):
                return False
        return True
    return _ip_is_safe(ip)


def _validate_clip_url(url: str) -> None:
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"}:
        raise ValueError("Only http(s) URLs are allowed.")
    if parsed.username or parsed.password:
        raise ValueError("URLs with credentials are not allowed.")
    host = parsed.hostname
    if not host:
        raise ValueError("A host name is required.")
    if not _host_is_safe(host):
        raise ValueError("That host is not allowed.")


class _ValidatingRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        _validate_clip_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _fetch_text(url: str) -> tuple[str, str]:
    """Return (title, body_text) for a URL."""
    _validate_clip_url(url)
    req = Request(url, headers={"User-Agent": "StudyMate-Clipper/1.0"})
    opener = urllib.request.build_opener(_ValidatingRedirectHandler())
    # Re-validate immediately before the request to narrow the DNS-rebinding window.
    _validate_clip_url(url)
    fetch_started = time.monotonic()
    # Bound both the per-read wait and the whole fetch so a slow server
    # cannot occupy a worker thread indefinitely.
    _CHUNK_TIMEOUT = 5
    _WALL_CLOCK_BUDGET = 10
    with opener.open(req, timeout=_CHUNK_TIMEOUT) as resp:
        _validate_clip_url(resp.geturl())
        content_type = resp.headers.get_content_type()
        if content_type not in _ALLOWED_CONTENT_TYPES:
            raise ValueError(f"Unsupported content type: {content_type}")
        raw_bytes = bytearray()
        while len(raw_bytes) <= MAX_CLIP_BYTES:
            if time.monotonic() - fetch_started > _WALL_CLOCK_BUDGET:
                raise TimeoutError("Fetching the page took too long.")
            to_read = min(8192, MAX_CLIP_BYTES - len(raw_bytes) + 1)
            if to_read <= 0:
                to_read = 1
            chunk = resp.read(to_read)
            if not chunk:
                break
            raw_bytes.extend(chunk)
            if len(raw_bytes) > MAX_CLIP_BYTES:
                raise ValueError("Response is too large.")
        raw_bytes = bytes(raw_bytes)
    raw = raw_bytes.decode("utf-8", errors="replace")
    title_match = re.search(r"<title[^>]*>(.*?)</title>", raw, re.I | re.S)
    if title_match:
        title = re.sub(r"<[^>]+>", "", title_match.group(1)).strip()
    else:
        title = urlparse(url).netloc
    # Defensively cap the length so a malicious/odd page cannot blow up the
    # column or carry an enormous string into the UI.
    title = title[:255].strip() or urlparse(url).netloc
    parser = _TextExtractor()
    parser.feed(raw)
    body = parser.text()
    # Collapse excessive whitespace.
    body = re.sub(r"\n{3,}", "\n\n", body)
    return title, body

from django.core.exceptions import ValidationError
from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.files.storage import default_storage
from django.shortcuts import redirect, render
from django.views.decorators.http import require_http_methods

from apps.courses.models import Course
from apps.documents.models import Document


class _TextExtractor(HTMLParser):
    _SKIP = {"script", "style", "nav", "footer", "header", "aside"}

    def __init__(self):
        super().__init__()
        self._skip_depth = 0
        self._chunks: list[str] = []

    def handle_starttag(self, tag, attrs):
        if tag in self._SKIP:
            self._skip_depth += 1

    def handle_endtag(self, tag):
        if tag in self._SKIP and self._skip_depth > 0:
            self._skip_depth -= 1

    def handle_data(self, data):
        if self._skip_depth == 0:
            text = data.strip()
            if text:
                self._chunks.append(text)

    def text(self) -> str:
        return "\n".join(self._chunks)


@login_required
def clip_view(request):
    courses = Course.objects.filter(owner=request.user, is_archived=False)
    if not courses.exists():
        messages.warning(request, "Create a course before clipping a page.")
        return redirect("courses:create")
    return render(request, "documents/clip.html", {"courses": courses})


@login_required
@require_http_methods(["POST"])
def clip_create_view(request):
    url = (request.POST.get("url") or "").strip()
    course_id = request.POST.get("course")
    try:
        course = Course.objects.get(pk=course_id, owner=request.user)
    except (Course.DoesNotExist, ValueError, TypeError, ValidationError):
        messages.error(request, "Choose a valid course.")
        return redirect("documents:clip")

    if not url.startswith(("http://", "https://")):
        messages.error(request, "Enter a valid http(s) URL.")
        return redirect("documents:clip")

    try:
        title, body = _fetch_text(url)
    except Exception as exc:  # noqa: BLE001
        messages.error(request, f"Could not fetch that page: {exc}")
        return redirect("documents:clip")

    if len(body) < 100:
        messages.error(request, "The page didn't contain enough readable text.")
        return redirect("documents:clip")

    from django.core.files.base import ContentFile

    safe_name = f"clip-{uuid.uuid4().hex[:8]}.txt"
    content = f"Source: {url}\nTitle: {title}\n\n{body}"
    from apps.documents.validators import UploadValidationError, check_document_caps

    try:
        check_document_caps(request.user, course, len(content.encode("utf-8")))
    except UploadValidationError as exc:
        messages.error(request, str(exc))
        return redirect("documents:clip")
    rel_path = default_storage.save(
        f"documents/{request.user.id}/{safe_name}",
        ContentFile(content.encode("utf-8")),
    )

    size = len(content.encode("utf-8"))
    document = Document.objects.create(
        owner=request.user,
        course=course,
        title=title[:255] or "Clipped page",
        original_filename=safe_name,
        file=rel_path,
        file_type=Document.FileType.TXT,
        file_size=size,
        status=Document.Status.PENDING,
    )

    # Enqueue processing.
    try:
        from apps.documents.tasks import process_document_task
        from apps.api.views_documents import _enqueue_processing

        _enqueue_processing(document)
    except Exception as exc:  # noqa: BLE001
        logger.exception("Enqueue failed for clipped document %s", document.id)
        try:
            process_document_task(str(document.id))
        except Exception as exc2:  # noqa: BLE001
            logger.exception("Inline processing failed for clipped document %s", document.id)
            try:
                document.mark_failed(f"Processing failed: {exc2}")
            except Exception:  # noqa: BLE001
                pass

    messages.success(request, f"Clipped '{title}' into your course.")
    return redirect("documents:detail", pk=document.id)
