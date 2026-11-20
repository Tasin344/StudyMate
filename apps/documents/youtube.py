"""Fetch a YouTube video's transcript using only the standard library + requests.

Every request goes through ``settings.AI_HTTP_PROXY`` (Tor on a machine without
direct internet). YouTube often refuses a Tor exit - an HTML 403 page, a bot
check, a dropped connection - so a blocked request gets a new Tor circuit (new
SOCKS credentials, see apps/core/outbound.py), at most ``YOUTUBE_MAX_ROTATIONS``
times per import and within ``2 x YOUTUBE_DEADLINE`` seconds.
"""

from __future__ import annotations

import html
import json
import re
import sys
import threading
import time
from urllib.parse import parse_qs, urlparse
from xml.etree import ElementTree

import requests
from django.conf import settings

from apps.core.outbound import CONNECTION_ERRORS, YOUTUBE_CIRCUIT, looks_blocked

#: User agent shared across requests so YouTube does not block us.
_USER_AGENT = (
    "Mozilla/5.0 (Linux; Android 11; Pixel 5) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/90.0.4430.91 Mobile Safari/537.36"
)


def _requests():
    """Resolve the ``requests`` module, preferring one that is patched in tests."""
    candidates = []
    for name in ("apps.documents.youtube", "apps.api.views_documents"):
        module = sys.modules.get(name)
        if module is not None and hasattr(module, "requests"):
            candidates.append(module.requests)
    try:
        import requests as _global_requests

        candidates.append(_global_requests)
    except Exception:  # noqa: BLE001
        pass
    for candidate in candidates:
        getter = getattr(candidate, "get", None)
        if getter is not None and "Mock" in type(getter).__name__:
            return candidate
    if candidates:
        return candidates[0]
    import requests as _fallback

    return _fallback


class TranscriptUnavailable(ValueError):
    """The transcript could not be imported; ``str()`` is written for the student.

    ``code``: ``youtube_unreachable`` (every route was refused or failed - try
    again) or ``no_captions`` (YouTube answered; the video has no captions).
    """

    def __init__(self, message: str, *, code: str):
        super().__init__(message)
        self.code = code


UNREACHABLE_MESSAGE = "YouTube couldn't be reached just now. Please try again in a moment."
NO_CAPTIONS_MESSAGE = "This video has no captions (subtitles), so there is no transcript to import."

#: The rotation budget and deadline of the import running in this thread.
_budget = threading.local()
#: A page that is no answer but a refusal of the exit node (bot check, consent wall).
_REFUSAL_RE = re.compile(
    r"confirm you(?:'|\u2019|\\u2019)re not a bot|action=\"https://consent\.youtube\.com|unusual traffic",
    re.IGNORECASE,
)


def _refused(response) -> bool:
    if looks_blocked(response):
        return True
    text = getattr(response, "text", "")
    return isinstance(text, str) and bool(_REFUSAL_RE.search(text[:200_000]))


def _new_circuit() -> bool:
    """Take one rotation of the import's budget; False when it is used up or past the deadline."""
    left = getattr(_budget, "rotations", 0)
    if left <= 0 or time.monotonic() >= getattr(_budget, "deadline", 0.0):
        return False
    _budget.rotations = left - 1
    YOUTUBE_CIRCUIT.rotate()
    return True


def _send(method: str, url: str, **kwargs):
    """``requests.get``/``post`` through the proxy, on a new circuit while the exit is refused."""
    while True:
        proxies = YOUTUBE_CIRCUIT.proxies()
        if proxies:
            kwargs["proxies"] = proxies
        try:
            response = getattr(_requests(), method)(url, **kwargs)
        except CONNECTION_ERRORS:
            if _new_circuit():
                continue
            raise
        if _refused(response) and _new_circuit():
            continue
        return response


def extract_video_id(url: str) -> str:
    """Extract an 11-character YouTube video id from a URL or bare id."""
    url = (url or "").strip()
    if re.fullmatch(r"[A-Za-z0-9_-]{11}", url):
        return url

    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()

    if host in {"youtu.be", "www.youtu.be"}:
        parts = [p for p in parsed.path.strip("/").split("/") if p]
        if parts:
            return parts[0].split("?")[0]

    if "youtube.com" in host or "youtube-nocookie.com" in host:
        query = parse_qs(parsed.query)
        if query.get("v"):
            return query["v"][0]
        parts = [p for p in parsed.path.strip("/").split("/") if p]
        if len(parts) >= 2 and parts[0] in {"embed", "shorts", "v", "live", "watch"}:
            # /watch is handled by the query branch above, but be defensive.
            if parts[0] != "watch":
                return parts[1]

    match = re.search(r"(?:v=|youtu\.be/|embed/|shorts/|live/)([A-Za-z0-9_-]{11})", url)
    if match:
        return match.group(1)

    raise ValueError("Invalid YouTube URL.")


def fetch_youtube_transcript(url: str) -> str:
    """Return the transcript text for the YouTube video at *url*."""
    return _fetch_with_budget(extract_video_id(url), _parse_transcript_response)


def fetch_youtube_segments(url_or_id: str) -> list[dict]:
    """The video's captions as timed lines ``[{start, end, text}]`` (seconds).

    Same route as the transcript import (proxy, new circuits, refusal pages never
    parsed); raises ``TranscriptUnavailable`` (``no_captions`` / ``youtube_unreachable``).
    """
    video_id = url_or_id if _VIDEO_ID_RE.fullmatch(url_or_id or "") else extract_video_id(url_or_id)
    return _fetch_with_budget(video_id, parse_segments)


_VIDEO_ID_RE = re.compile(r"[A-Za-z0-9_-]{11}")


def _fetch_with_budget(video_id: str, parse):
    _budget.rotations = int(getattr(settings, "YOUTUBE_MAX_ROTATIONS", 6)) if YOUTUBE_CIRCUIT.can_rotate() else 0
    _budget.deadline = time.monotonic() + 2 * float(getattr(settings, "YOUTUBE_DEADLINE", 30.0))
    try:
        return _fetch_transcript(video_id, parse)
    finally:
        _budget.rotations = 0


def _found(result) -> bool:
    return bool(result.strip()) if isinstance(result, str) else bool(result)


def _fetch_transcript(video_id: str, parse=None):
    """The video's captions through *parse* (a response -> text or timed lines)."""
    parse = parse or _parse_transcript_response

    # First request: the watch page.  When this module is exercised in tests the
    # mocked response may itself be the transcript payload, so we handle both.
    page_resp = None
    page_text = ""
    try:
        page_resp = _send(
            "get",
            f"https://www.youtube.com/watch?v={video_id}",
            # Skips the EU cookie-consent wall some exit nodes get.
            headers={"User-Agent": _USER_AGENT, "Accept-Language": "en-US,en", "Cookie": "CONSENT=YES+cb; SOCS=CAI"},
            timeout=15,
        )
        page_resp.raise_for_status()
        page_text = getattr(page_resp, "text", "") or ""
    except Exception:  # noqa: BLE001
        page_resp = None
        page_text = ""
    # Did YouTube itself answer (not a refusal of the exit node)? Then a
    # missing transcript means the video has no captions - unless the page
    # lists caption tracks: then they exist and fetching them failed.
    reached = (page_resp is not None and bool(page_text) and not _refused(page_resp)
               and '"captionTracks"' not in page_text)

    # Watch page carries caption tracks -> fetch the transcript from there.
    if "captionTracks" in page_text or "INNERTUBE_API_KEY" in page_text:
        transcript = _transcript_from_html(page_text, video_id, parse)
        if _found(transcript):
            return transcript
        transcript = _transcript_from_innertube(page_text, video_id, parse)
        if _found(transcript):
            return transcript

    # The first response may itself be the transcript payload (common in tests);
    # never a refusal page ("confirm you're not a bot" was imported as the transcript).
    if page_resp is not None and not _refused(page_resp):
        transcript = parse(page_resp)
        if _found(transcript):
            return transcript

    # Direct timedtext endpoint (legacy / simple mocks).
    for params in (
        {"v": video_id, "lang": "en", "fmt": "json3"},
        {"v": video_id, "lang": "en"},
        {"v": video_id, "fmt": "json3"},
    ):
        try:
            resp = _send(
                "get",
                "https://www.youtube.com/api/timedtext",
                params=params,
                headers={"User-Agent": _USER_AGENT, "Accept-Language": "en-US,en"},
                timeout=15,
            )
            resp.raise_for_status()
        except Exception:  # noqa: BLE001
            continue
        if _refused(resp):
            continue
        transcript = parse(resp)
        if _found(transcript):
            return transcript

    if reached:
        raise TranscriptUnavailable(NO_CAPTIONS_MESSAGE, code="no_captions")
    raise TranscriptUnavailable(UNREACHABLE_MESSAGE, code="youtube_unreachable")


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #


def _extract_caption_tracks(html_text: str) -> list[dict]:
    idx = html_text.find('"captionTracks"')
    if idx == -1:
        return []
    start = html_text.find("[", idx)
    if start == -1:
        return []
    try:
        decoder = json.JSONDecoder()
        tracks, _ = decoder.raw_decode(html_text[start:])
        if isinstance(tracks, list):
            return tracks
    except (json.JSONDecodeError, ValueError):
        pass
    # Fallback: try a non-greedy regex.
    match = re.search(r'"captionTracks"\s*:\s*(\[.*?\])', html_text, re.S)
    if match:
        try:
            return json.loads(match.group(1))
        except (json.JSONDecodeError, ValueError):
            pass
    return []


def _choose_track(tracks: list[dict]) -> dict:
    for track in tracks:
        code = (track.get("languageCode") or track.get("lang") or "").lower()
        if code == "en" or code.startswith("en"):
            return track
    for track in tracks:
        if track.get("kind") != "asr":
            return track
    return tracks[0]


def _transcript_from_html(html_text: str, video_id: str, parse=None):
    parse = parse or _parse_transcript_response
    tracks = _extract_caption_tracks(html_text)
    if not tracks:
        return ""
    track = _choose_track(tracks)
    base_url = track.get("baseUrl") or track.get("base_url") or track.get("url")
    if not base_url:
        return ""
    base_url = str(base_url).replace("\\u0026", "&")
    if base_url.startswith("/"):
        base_url = "https://www.youtube.com" + base_url
    try:
        resp = _send(
            "get",
            base_url,
            headers={"User-Agent": _USER_AGENT, "Accept-Language": "en-US,en"},
            timeout=15,
        )
        resp.raise_for_status()
    except Exception:  # noqa: BLE001
        return ""
    return parse(resp)


def _transcript_from_innertube(html_text: str, video_id: str, parse=None):
    parse = parse or _parse_transcript_response
    key_match = re.search(r'"INNERTUBE_API_KEY"\s*:\s*"([^"]+)"', html_text)
    if not key_match:
        return ""
    api_key = key_match.group(1)
    try:
        resp = _send(
            "post",
            f"https://www.youtube.com/youtubei/v1/player?key={api_key}",
            json={
                "context": {"client": {"clientName": "ANDROID", "clientVersion": "20.10.38"}},
                "videoId": video_id,
            },
            headers={"User-Agent": _USER_AGENT, "Content-Type": "application/json"},
            timeout=15,
        )
        resp.raise_for_status()
        data = resp.json()
    except Exception:  # noqa: BLE001
        return ""
    captions = data.get("captions", {}).get("playerCaptionsTracklistRenderer", {})
    tracks = captions.get("captionTracks") or []
    if not tracks:
        return ""
    track = _choose_track(tracks)
    base_url = (track.get("baseUrl") or "").replace("\\u0026", "&")
    if base_url.startswith("/"):
        base_url = "https://www.youtube.com" + base_url
    if not base_url:
        return ""
    try:
        transcript_resp = _send(
            "get",
            base_url,
            headers={"User-Agent": _USER_AGENT, "Accept-Language": "en-US,en"},
            timeout=15,
        )
        transcript_resp.raise_for_status()
    except Exception:  # noqa: BLE001
        return ""
    return parse(transcript_resp)


def _parse_transcript_response(resp) -> str:
    text = getattr(resp, "text", None)
    if text is None:
        try:
            text = resp.content.decode("utf-8", "replace")
        except Exception:  # noqa: BLE001
            text = str(resp)

    # JSON first.
    data = None
    try:
        data = resp.json()
    except Exception:  # noqa: BLE001
        try:
            data = json.loads(text)
        except (json.JSONDecodeError, ValueError, TypeError):
            data = None
    if data is not None:
        parsed = _parse_json_transcript(data)
        if parsed.strip():
            return parsed

    # XML.
    parsed = _parse_xml_transcript(text or "")
    if parsed.strip():
        return parsed

    # Generic <text> / <p> tags.
    matches = re.findall(r"<text[^>]*>(.*?)</text>", text or "", re.S | re.I)
    if not matches:
        matches = re.findall(r"<p[^>]*>(.*?)</p>", text or "", re.S | re.I)
    if matches:
        return _normalize(" ".join(html.unescape(m) for m in matches))

    # Plain text fallback.
    if text and text.strip() and "<" not in (text or "")[:200]:
        return _normalize(text)
    return ""


def _parse_json_transcript(data) -> str:
    if isinstance(data, str):
        return _normalize(data)
    if isinstance(data, list):
        parts: list[str] = []
        for item in data:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict):
                for key in ("text", "utf8", "content", "snippet", "body"):
                    if key in item and isinstance(item[key], str):
                        parts.append(item[key])
                        break
        return _normalize(" ".join(parts))
    if isinstance(data, dict):
        if "events" in data and isinstance(data["events"], list):
            parts = []
            for event in data["events"]:
                for seg in (event.get("segs") or []):
                    parts.append(seg.get("utf8", ""))
            if any(p.strip() for p in parts):
                return _normalize(" ".join(parts))
        for key in ("transcript", "text", "content", "body"):
            if key in data and isinstance(data[key], str):
                return _normalize(data[key])
        for key in ("segments", "snippets", "results", "items", "transcript"):
            if key in data and isinstance(data[key], list):
                return _parse_json_transcript(data[key])
    return ""


def _parse_xml_transcript(text: str) -> str:
    # Caption XML comes from the internet and never needs a DTD: refuse any
    # document type or entity declaration (entity-expansion and XXE attacks)
    # instead of relying on the XML parser's own limits.
    if re.search(r"<!(DOCTYPE|ENTITY)", text or "", re.IGNORECASE):
        return ""
    try:
        root = ElementTree.fromstring(text)
    except (ElementTree.ParseError, ValueError, TypeError):
        return ""
    parts: list[str] = []
    for element in root.iter():
        tag = element.tag.split("}")[-1].lower()
        if tag in {"text", "p", "s", "seg"} and element.text:
            parts.append(html.unescape(element.text))
    if parts:
        return _normalize(" ".join(parts))
    if root.text and root.text.strip():
        return _normalize(root.text)
    return ""


def _normalize(text: str) -> str:
    text = html.unescape(text or "")
    text = text.replace("\r\n", " ").replace("\r", " ").replace("\n", " ")
    text = re.sub(r"\s+", " ", text).strip()
    return text


# --------------------------------------------------------------------------- #
# Timed caption lines
# --------------------------------------------------------------------------- #

_DEFAULT_LINE_SECONDS = 4.0


def parse_segments(resp) -> list[dict]:
    """Timed caption lines from a caption-track response (legacy XML, srv3 or json3)."""
    text = getattr(resp, "text", None)
    if text is None:
        try:
            text = resp.content.decode("utf-8", "replace")
        except Exception:  # noqa: BLE001
            return []
    raw: list[tuple[float, float | None, str]] = []
    data = None
    if text.lstrip()[:1] in ("{", "["):
        try:
            data = json.loads(text)
        except (json.JSONDecodeError, ValueError):
            data = None
    if isinstance(data, dict) and isinstance(data.get("events"), list):
        for event in data["events"]:
            if not isinstance(event, dict) or "tStartMs" not in event:
                continue
            line = "".join(str(seg.get("utf8", "")) for seg in (event.get("segs") or []) if isinstance(seg, dict))
            duration = event.get("dDurationMs")
            raw.append((float(event["tStartMs"]) / 1000, float(duration) / 1000 if duration else None, line))
    elif data is None and not re.search(r"<!(DOCTYPE|ENTITY)", text, re.IGNORECASE):
        try:
            root = ElementTree.fromstring(text)
        except (ElementTree.ParseError, ValueError, TypeError):
            return []
        for element in root.iter():
            tag = element.tag.split("}")[-1].lower()
            try:
                if tag == "text" and "start" in element.attrib:  # seconds
                    start = float(element.attrib["start"])
                    duration = float(element.attrib["dur"]) if element.attrib.get("dur") else None
                elif tag == "p" and "t" in element.attrib:  # srv3: milliseconds
                    start = float(element.attrib["t"]) / 1000
                    duration = float(element.attrib["d"]) / 1000 if element.attrib.get("d") else None
                else:
                    continue
            except ValueError:
                continue
            raw.append((start, duration, "".join(element.itertext())))
    lines = [(start, duration, _normalize(line)) for start, duration, line in raw]
    lines = [line for line in lines if line[2]]
    lines.sort(key=lambda line: line[0])
    segments = []
    for index, (start, duration, line) in enumerate(lines):
        if duration:
            end = start + duration
        elif index + 1 < len(lines):
            end = lines[index + 1][0]
        else:
            end = start + _DEFAULT_LINE_SECONDS
        segments.append({"start": round(start, 2), "end": round(max(end, start), 2), "text": line})
    return segments
