"""YouTube video suggestions, ranked against the student's own notes.

The tutor suggests videos for a topic (a chat request such as "youtube video on
LDA", or a weak concept's "Watch a video"). The list comes from the YouTube
Data API v3 (``search.list`` - 100 quota units - then ``videos.list`` - 1 unit
- for lengths, views and full descriptions), cached per (query, language) for
``YOUTUBE_CACHE_SECONDS``. StudyMate then re-ranks the candidates locally, with
no model call:

* similarity between each video's title + description and the passages the
  tutor's own search finds in the student's notes for the topic (the local
  hashed embedder, the same one the index uses);
* how much of the topic the title covers, and YouTube's own order;
* language: ``en`` drops titles written in other scripts than Latin and
  Bengali (YouTube's language hint is weak - a live search returned an Arabic
  video); ``bn`` searches with "bangla" and prefers Bengali/Banglish titles;
* a mild popularity prior; Shorts and long streams are dropped.

Each pick says why it matches: key terms it shares with the notes and the
document/page they come from. Without a key, switched off, over quota, offline
or blocked, the student gets a "Search on YouTube" link instead - never an
error. See docs/superpowers/specs/2026-11-19-youtube-suggestions-design.md.
"""

from __future__ import annotations

import hashlib
import html
import logging
import math
import re
import time
import unicodedata
from collections import Counter
from datetime import datetime, timedelta
from urllib.parse import quote_plus

import requests
from django.conf import settings
from django.core.cache import cache

from apps.ai_engine.intents import mentions_bangla, video_topic
from apps.ai_engine.language import detect_language
from apps.core.outbound import CONNECTION_ERRORS, YOUTUBE_CIRCUIT, looks_blocked

from .text import STOPWORDS, content_tokens

logger = logging.getLogger("studymate.learner")

SEARCH_URL = "https://www.googleapis.com/youtube/v3/search"
VIDEOS_URL = "https://www.googleapis.com/youtube/v3/videos"
RESULTS_URL = "https://www.youtube.com/results?search_query="
WATCH_URL = "https://www.youtube.com/watch?v="

YOUTUBE = "youtube"
SEARCH_LINK = "search_link"

_CACHE_PREFIX = "videos:yt:v2:"  # v2: candidates carry published_at
_QUOTA_KEY = "videos:yt:quota-exhausted"
_QUOTA_REASONS = {"quotaExceeded", "dailyLimitExceeded", "rateLimitExceeded", "userRateLimitExceeded"}
_VIDEO_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")
_DURATION_RE = re.compile(r"^P(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?)?$")

#: Words that say nothing about the content of a video ("why it matches" never shows them).
_GENERIC = frozenset("""
    video videos lecture lectures tutorial tutorials class classes explained explain explanation part full course
    learn learning easy easiest best simple simply complete guide beginner beginners basic basics shorts short live
    bangla bengali english hindi urdu chapter lesson lessons today minute minutes hour hours subscribe channel watch
    like share comment playlist link links free online exam exams question questions answer answers solution
    solutions problem problems example examples step steps way ways thing things lot also get make made know
    http https www com youtube instagram facebook twitter telegram whatsapp discord patreon tiktok
    based ask asks asked asking material materials project projects document documents file files help helps
    helped need needs want wants give gives show shows look find finds work works working really actually
    everything something anything good great important different specific real world people student students
    know start started able provide provides provided include includes including
""".split()) | STOPWORDS
_SPAM_LINE_RE = re.compile(
    r"subscribe|follow|instagram|facebook|twitter|telegram|whatsapp|discord|patreon|tiktok|linkedin|merch|"
    r"sponsor|affiliate|donate|join (?:this|our|my) channel|business enquir|contact",
    re.IGNORECASE,
)
_URL_RE = re.compile(r"https?://\S+|www\.\S+")
_OTHER_LANGUAGE_RE = re.compile(r"\b(?:hindi|urdu|arabic|tamil|telugu|marathi|nepali)\b", re.IGNORECASE)
_BANGLISH_TITLE_RE = re.compile(r"\b(?:bangla|bengali|banglay)\b|বাংলা", re.IGNORECASE)
_SUBJECT_DROP = frozenset("introduction intro to of and the a an fundamentals basics course lab theory".split())
#: Course-code prefixes of Bangladeshi universities -> the subject YouTube understands.
_DEPARTMENTS = {
    "CSE": "computer science", "CS": "computer science", "CIS": "computer science", "SWE": "software engineering",
    "EEE": "electrical engineering", "EE": "electrical engineering", "ETE": "electronics", "ECE": "electronics",
    "ME": "mechanical engineering", "CE": "civil engineering", "IPE": "industrial engineering",
    "MAT": "mathematics", "MATH": "mathematics", "STA": "statistics", "STAT": "statistics", "PHY": "physics",
    "CHE": "chemistry", "CHEM": "chemistry", "BIO": "biology", "MIC": "microbiology", "PHR": "pharmacy",
    "BBA": "business", "BUS": "business", "MKT": "marketing", "FIN": "finance", "ACC": "accounting",
    "ECO": "economics", "ECON": "economics", "ENG": "English", "ARC": "architecture",
}
_ROMAN_RE = re.compile(r"^(?:i|ii|iii|iv|v|vi|vii|viii|ix|x|xi|xii)$", re.IGNORECASE)


class YouTubeUnavailable(Exception):
    """The YouTube API cannot be used now; ``reason`` says why (for logs, never shown)."""

    def __init__(self, reason: str, detail: str = ""):
        self.reason = reason
        super().__init__(f"{reason}: {detail}" if detail else reason)


# ---------------------------------------------------------------------------
# Small pure helpers
# ---------------------------------------------------------------------------
def parse_duration(value: str) -> int:
    """Seconds of an ISO 8601 duration (``PT1H2M3S``); 0 when unknown (live, garbage)."""
    match = _DURATION_RE.match((value or "").strip())
    if not match:
        return 0
    days, hours, minutes, seconds = (int(part or 0) for part in match.groups())
    return days * 86400 + hours * 3600 + minutes * 60 + seconds


def script_of(text: str) -> str:
    """``latin``, ``bengali`` or ``other``: the script most of the title's letters are in.

    A few letters of another script (an Arabic title with "LDA" in it) make it
    ``other``: a title is only Latin or Bengali when nearly all of it is.
    """
    counts = Counter()
    for char in unicodedata.normalize("NFC", text or ""):
        if not unicodedata.category(char).startswith("L") and not unicodedata.category(char).startswith("M"):
            continue
        code = ord(char)
        if 0x0980 <= code <= 0x09FF:
            counts["bengali"] += 1
        elif char.isascii() or 0x00C0 <= code <= 0x024F or 0x1E00 <= code <= 0x1EFF:
            counts["latin"] += 1
        else:
            counts["other"] += 1
    total = sum(counts.values())
    if not total:
        return "latin"
    if counts["other"] >= 2 and counts["other"] >= 0.15 * total:
        return "other"
    return "bengali" if counts["bengali"] >= 0.3 * total else "latin"


def language_ok(title: str, language: str) -> bool:
    """May a video with this title be shown to a student who wants ``language``?"""
    if script_of(title) == "other":
        return False
    return not _OTHER_LANGUAGE_RE.search(title or "")


def _banglaish(title: str, audio: str = "") -> bool:
    """A Bangla video: Bengali script, "bangla" in the title, Banglish or Bengali audio."""
    if (audio or "").lower().startswith("bn") or script_of(title) == "bengali" or _BANGLISH_TITLE_RE.search(title):
        return True
    return detect_language(title).language == "banglish"


def search_url(query: str) -> str:
    return RESULTS_URL + quote_plus(query or "")


def course_subject(course) -> str:
    """The subject a course is about ("Software Development IV" -> "Software Development").

    Codes, numbers and roman numerals are dropped; a title that is only a code
    ("SDP4") gives no subject.
    """
    title = (getattr(course, "title", "") or "").strip()
    words = []
    for word in title.split():
        bare = word.strip(",.:;()[]-/")
        if not bare or any(ch.isdigit() for ch in bare) or _ROMAN_RE.match(bare):
            continue
        if not words and bare.lower() in _SUBJECT_DROP:
            continue  # "Introduction to ..."
        words.append(bare)
    while words and words[-1].lower() in _SUBJECT_DROP:
        words.pop()
    if not words or (len(words) == 1 and words[0].isupper() and len(words[0]) <= 5):
        # A title such as "SDP4" says nothing to YouTube: the code's department does.
        prefix = re.match(r"\s*([A-Za-z]+)", getattr(course, "code", "") or "")
        return _DEPARTMENTS.get(prefix.group(1).upper(), "") if prefix else ""
    return " ".join(words)


def build_query(topic: str, subject: str, language: str) -> str:
    """The YouTube search: the topic, the course subject (if not in it), "bangla" for Bangla."""
    parts = [topic.strip()]
    topic_words = {w.casefold() for w in re.findall(r"\w+", topic)}
    subject_words = [w for w in re.findall(r"\w+", subject or "")]
    if subject_words and not {w.casefold() for w in subject_words} <= topic_words:
        parts.append(subject.strip())
    query = " ".join(p for p in parts if p)
    if language == "bn" and script_of(query) != "bengali" and not _BANGLISH_TITLE_RE.search(query):
        query += " bangla"
    return re.sub(r"\s+", " ", query).strip()[:150]


def resolve_language(text: str, requested: str | None) -> str:
    """``en``/``bn`` as chosen; ``auto`` follows the request (Bangla, Banglish or "in bangla" -> ``bn``)."""
    if requested in ("en", "bn"):
        return requested
    if mentions_bangla(text) or (text and not detect_language(text).is_english):
        return "bn"
    return "en"


def _clean_description(text: str) -> str:
    lines = [line for line in (text or "").splitlines() if not _SPAM_LINE_RE.search(line)]
    text = _URL_RE.sub(" ", " ".join(lines))
    text = re.sub(r"#\w+", " ", text)
    return re.sub(r"\s+", " ", text).strip()[:1200]


def candidate_from_api(item: dict, position: int) -> dict:
    """A ``videos.list`` item as a candidate (``position`` = YouTube's own rank)."""
    vid = str(item.get("id") or "")
    snippet = item.get("snippet") or {}
    thumbnails = snippet.get("thumbnails") or {}
    thumb = ((thumbnails.get("medium") or thumbnails.get("high") or thumbnails.get("default") or {}).get("url")
             or "")
    if not thumb.startswith("https://i.ytimg.com/"):
        thumb = f"https://i.ytimg.com/vi/{vid}/mqdefault.jpg"
    try:
        views = int((item.get("statistics") or {}).get("viewCount") or 0)
    except (TypeError, ValueError):
        views = 0
    return {
        "id": vid,
        "title": html.unescape(snippet.get("title") or "").strip(),
        "channel": html.unescape(snippet.get("channelTitle") or "").strip(),
        "description": _clean_description(html.unescape(snippet.get("description") or "")),
        "duration_seconds": parse_duration((item.get("contentDetails") or {}).get("duration") or ""),
        "views": views,
        "published_at": str(snippet.get("publishedAt") or ""),
        "thumbnail": thumb,
        "audio": (snippet.get("defaultAudioLanguage") or snippet.get("defaultLanguage") or "").lower(),
        "position": position,
    }


# ---------------------------------------------------------------------------
# YouTube Data API
# ---------------------------------------------------------------------------
def _seconds_to_quota_reset() -> int:
    """The daily quota resets at midnight Pacific time."""
    try:
        from zoneinfo import ZoneInfo

        now = datetime.now(ZoneInfo("America/Los_Angeles"))
        midnight = (now + timedelta(days=1)).replace(hour=0, minute=5, second=0, microsecond=0)
        return max(300, int((midnight - now).total_seconds()))
    except Exception:  # noqa: BLE001
        return 3600


def _api_get(url: str, params: dict, state: dict) -> dict:
    """One API call through the proxy; a new Tor circuit when the exit is blocked or cut off."""
    while True:
        remaining = state["deadline"] - time.monotonic()
        if remaining <= 0:
            raise YouTubeUnavailable("timeout")
        try:
            response = requests.get(
                url, params=params, timeout=min(float(settings.YOUTUBE_TIMEOUT), remaining),
                proxies=YOUTUBE_CIRCUIT.proxies(),
            )
        except CONNECTION_ERRORS as exc:
            if state["rotations"] > 0:
                state["rotations"] -= 1
                logger.warning("YouTube API: network failure (%s); new proxy circuit (%d left).",
                               type(exc).__name__, state["rotations"])
                YOUTUBE_CIRCUIT.rotate()
                continue
            raise YouTubeUnavailable("offline", type(exc).__name__) from exc
        if looks_blocked(response):
            if state["rotations"] > 0:
                state["rotations"] -= 1
                logger.warning("YouTube API: blocked exit node (HTML %s); new proxy circuit (%d left).",
                               response.status_code, state["rotations"])
                YOUTUBE_CIRCUIT.rotate()
                continue
            raise YouTubeUnavailable("blocked", f"HTML {response.status_code}")
        try:
            data = response.json()
        except ValueError:
            if state["rotations"] > 0:
                # Through Tor a garbled body is nearly always a cut-off response.
                state["rotations"] -= 1
                YOUTUBE_CIRCUIT.rotate()
                continue
            raise YouTubeUnavailable("bad_response", f"HTTP {response.status_code}") from None
        status = int(getattr(response, "status_code", 200) or 200)
        error = data.get("error") if isinstance(data, dict) else None
        if status >= 400 or error:
            reasons = {str(e.get("reason")) for e in ((error or {}).get("errors") or []) if isinstance(e, dict)}
            if reasons & _QUOTA_REASONS:
                cache.set(_QUOTA_KEY, True, _seconds_to_quota_reset())
                raise YouTubeUnavailable("quota", ",".join(sorted(reasons)))
            if status in (400, 401, 403):
                raise YouTubeUnavailable("key", ",".join(sorted(reasons)) or f"HTTP {status}")
            raise YouTubeUnavailable("error", f"HTTP {status}")
        return data if isinstance(data, dict) else {}


def fetch_candidates(query: str, language: str) -> list[dict]:
    """The candidate videos for a query (cached); raises :class:`YouTubeUnavailable`."""
    key = (getattr(settings, "YOUTUBE_API_KEY", "") or "").strip()
    if not getattr(settings, "VIDEO_SUGGESTIONS_ENABLED", True) or not key:
        raise YouTubeUnavailable("off")
    region = (getattr(settings, "YOUTUBE_REGION_CODE", "") or "").strip().upper()
    digest = hashlib.sha256(f"{language}|{region}|{query.casefold()}".encode("utf-8")).hexdigest()[:40]
    cache_key = _CACHE_PREFIX + digest
    cached = cache.get(cache_key)
    if cached is not None:
        return cached
    if cache.get(_QUOTA_KEY):
        raise YouTubeUnavailable("quota", "remembered")

    state = {
        "deadline": time.monotonic() + float(settings.YOUTUBE_DEADLINE),
        "rotations": int(settings.YOUTUBE_MAX_ROTATIONS) if YOUTUBE_CIRCUIT.can_rotate() else 0,
    }
    params = {
        "part": "snippet", "q": query, "type": "video", "maxResults": int(settings.YOUTUBE_SEARCH_RESULTS),
        "videoEmbeddable": "true", "safeSearch": "strict", "relevanceLanguage": language, "key": key,
    }
    if region:
        params["regionCode"] = region
    found = _api_get(SEARCH_URL, params, state)
    ids = []
    for item in found.get("items") or []:
        vid = ((item or {}).get("id") or {}).get("videoId")
        if isinstance(vid, str) and _VIDEO_ID_RE.match(vid) and vid not in ids:
            ids.append(vid)
    candidates: list[dict] = []
    if ids:
        details = _api_get(VIDEOS_URL, {"part": "snippet,contentDetails,statistics", "id": ",".join(ids),
                                        "key": key, "maxResults": len(ids)}, state)
        by_id = {item.get("id"): item for item in details.get("items") or [] if isinstance(item, dict)}
        candidates = [candidate_from_api(by_id[vid], position) for position, vid in enumerate(ids) if vid in by_id]
    cache.set(cache_key, candidates, int(settings.YOUTUBE_CACHE_SECONDS))
    logger.info("YouTube search %r (%s): %d videos", query, language, len(candidates))
    return candidates


# ---------------------------------------------------------------------------
# The student's notes and the ranking
# ---------------------------------------------------------------------------
def notes_for(user, course, topic: str) -> list[dict]:
    """The student's passages about ``topic`` (the tutor's own scoped search; no model call)."""
    if not (topic or "").strip():
        return []
    try:
        from apps.ai_engine.rag import RAGService

        service = RAGService()
        user_id, course_id = str(user.id), str(course.id)
        understanding = service.understand(topic, course_id=course_id,
                                           index=service.lexical_index(user_id, course_id), use_llm=False)
        result = service.search(topic, user_id=user_id, course_id=course_id, understanding=understanding)
    except Exception:  # noqa: BLE001 - the list works without the notes
        logger.warning("Could not read the notes for video suggestions", exc_info=True)
        return []
    passages = []
    for chunk in result.chunks or []:
        # ``page_label`` may be just the kind ("Page"); the number is in ``page_number``.
        number = getattr(chunk, "page_number", None)
        label = str(getattr(chunk, "page_label", "") or "")
        page = str(number) if isinstance(number, int) and number > 0 else (label if re.search(r"\d", label) else "")
        passages.append({
            "text": getattr(chunk, "text", "") or "",
            "document": getattr(chunk, "document_title", "") or "",
            "page": page,
            "similarity": float(getattr(chunk, "similarity", 0.0) or 0.0),
        })
    return passages


def _cosine(a: list[float], b: list[float]) -> float:
    return sum(x * y for x, y in zip(a, b))  # the local embedder's vectors are L2-normalised


def _terms(text: str) -> list[str]:
    return [t for t in content_tokens(text) if len(t) >= 3 and t not in _GENERIC and not t.isdigit()]


_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?।])\s+|\n+")
_LIST_MARKER_RE = re.compile(r"^(?:[a-z0-9ivx]{1,4}[.)]|[-•*])\s+", re.IGNORECASE)
#: Longest quote of the notes on a card.
QUOTE_CHARS = 180


def topic_sentences(passages: list[dict], topic_terms: set[str]) -> list[tuple[str, int]]:
    """``(sentence, passage index)`` for every sentence of the notes that names the topic."""
    found = []
    for index, passage in enumerate(passages):
        for sentence in _SENTENCE_SPLIT_RE.split(passage.get("text") or ""):
            sentence = _LIST_MARKER_RE.sub("", " ".join(sentence.split()))
            if len(sentence) >= 12 and topic_terms & set(content_tokens(sentence)):
                found.append((sentence, index))
    return found


def quote_of(sentence: str, topic_terms: set[str]) -> str:
    """The sentence, cut to QUOTE_CHARS around where it names the topic."""
    if len(sentence) <= QUOTE_CHARS:
        return sentence
    lowered = sentence.lower()
    hits = [lowered.find(term) for term in topic_terms if lowered.find(term) >= 0]
    start = max(0, min(hits) - 60) if hits else 0
    start = sentence.rfind(" ", 0, start) + 1 if start else 0
    piece = sentence[start:start + QUOTE_CHARS - 2].rsplit(" ", 1)[0]
    return ("…" if start else "") + piece + "…"


#: A word in more than this share of the course's passages says nothing about
#: one topic ("system", "data" in a project proposal): never a "why" term.
_COURSE_WIDE_SHARE = 1 / 3


def course_df(user, course) -> tuple[int, Counter] | None:
    """``(passages, document frequency per term)`` over the course's indexed text.

    From the course's keyword (BM25) index, so no extra database read; cached
    per index version. None when there is no index (the ranking then orders
    terms by how often the topic's passages use them).
    """
    try:
        from apps.ai_engine.rag import RAGService

        index = RAGService().lexical_index(str(user.id), str(course.id))
        entries = list(getattr(index, "_entries", None) or [])
    except Exception:  # noqa: BLE001 - the ranking works without it
        logger.warning("Could not read the course index for video suggestions", exc_info=True)
        return None
    if not entries:
        return None
    key = f"videos:df:{course.id}:{getattr(index, 'version', '')}:{len(entries)}"
    cached = cache.get(key)
    if cached is not None:
        return cached
    counts: Counter = Counter()
    for entry in entries:
        counts.update(set(_terms(entry.get("text") or "")))
    result = (len(entries), counts)
    cache.set(key, result, 3600)
    return result


def rank(candidates: list[dict], passages: list[dict], *, topic: str, language: str, shown: int,
         course_df: tuple[int, Counter] | None = None) -> list[dict]:
    """The best ``shown`` videos for the student, each with its match and why.

    ``course_df`` (see :func:`course_df`) makes "why" name the topic's own
    words: a term's weight is how many of the topic's passages use it times
    how rare it is in the whole course (tf-idf).
    """
    from apps.ai_engine.verification import local_embedder

    low = int(getattr(settings, "VIDEO_MIN_SECONDS", 120))
    high = int(getattr(settings, "VIDEO_MAX_SECONDS", 7200))
    pool = [
        c for c in candidates
        if low <= int(c.get("duration_seconds") or 0) <= high
        and language_ok(c.get("title", ""), language)
        and not (c.get("audio") and c["audio"][:2] not in ("en", "bn"))
    ]
    if not pool:
        return []

    notes = [p for p in passages if (p.get("text") or "").strip()]
    reference = [p["text"] for p in notes] or [topic]
    texts = [f"{c['title']} {c['title']} {c.get('description', '')}" for c in pool]
    vectors = local_embedder(texts + reference)
    video_vectors, note_vectors = vectors[:len(pool)], vectors[len(pool):]

    topic_terms = set(_terms(topic)) or set(content_tokens(topic))
    # The sentences of the notes that name the topic carry the explanation:
    # a passage's other sentences may be about something else entirely.
    sentences = topic_sentences(notes, topic_terms)
    units = [sentence for sentence, _ in sentences] or [passage["text"] for passage in notes]
    # Document frequency over those units; ties keep the order the notes use them in.
    note_terms = Counter()
    first_seen: dict[str, int] = {}
    for unit in units:
        for term in dict.fromkeys(_terms(unit)):
            note_terms[term] += 1
            first_seen.setdefault(term, len(first_seen))
    if course_df and course_df[0] > 0:
        passages_total, df = course_df
        too_common = max(2, passages_total * _COURSE_WIDE_SHARE)

        def weight(term: str) -> float:
            return note_terms[term] * math.log((passages_total + 1) / (df.get(term, 0) + 1))

        note_terms = Counter({term: count for term, count in note_terms.items()
                              if df.get(term, 0) <= too_common or passages_total < 6})
        ordered_terms = sorted(note_terms, key=lambda term: (-weight(term), first_seen[term]))
    else:
        ordered_terms = sorted(note_terms, key=lambda term: (-note_terms[term], first_seen[term]))
    total = max(1, len(candidates))

    ranked = []
    for candidate, vector in zip(pool, video_vectors):
        sims = [_cosine(vector, other) for other in note_vectors]
        best = max(range(len(sims)), key=sims.__getitem__) if sims else 0
        similarity = max(0.0, sims[best]) if sims else 0.0
        video_terms = set(_terms(f"{candidate['title']} {candidate.get('description', '')}"))
        title_terms = set(content_tokens(candidate["title"]))
        # Every result shares the searched words; the notes' other terms show the match.
        shared = [term for term in ordered_terms if term in video_terms and term not in topic_terms]
        # Terms in the video's title first: they say what the video is about.
        why = sorted(shared, key=lambda term: term not in title_terms)[:4]
        coverage = len(topic_terms & title_terms) / len(topic_terms) if topic_terms else 0.0
        # Hashed bag-of-words cosines of a video text and a passage stay below ~0.5.
        if notes:
            notes_score = 0.6 * min(1.0, similarity / 0.5) + 0.4 * min(1.0, len(shared) / 6)
        else:
            notes_score = min(1.0, similarity / 0.5)
        popularity = min(1.0, math.log10(int(candidate.get("views") or 0) + 1) / 7)
        order = 1 - int(candidate.get("position") or 0) / total
        bangla = _banglaish(candidate["title"], candidate.get("audio", ""))
        if language == "bn":
            fit = 1.0 if bangla else 0.0
        else:  # English: Bengali-script titles are kept, a little lower
            fit = 0.4 if script_of(candidate["title"]) == "bengali" else 1.0
        # A student who asks for Bangla wants Bangla first: the language weighs more then.
        w_notes, w_cover, w_pop, w_order, w_fit = (0.45, 0.15, 0.05, 0.05, 0.30) if language == "bn" else \
            (0.6, 0.15, 0.08, 0.05, 0.12)
        score = w_notes * notes_score + w_cover * coverage + w_pop * popularity + w_order * order + w_fit * fit
        source, quote = None, ""
        if sentences and why:
            # The sentence about the topic that shares most with this video.
            sentence, index = max(sentences, key=lambda pair: (
                len(video_terms & set(_terms(pair[0]))), -sentences.index(pair)))
            quote = quote_of(sentence, topic_terms)
            best = index
        if notes and why:
            note = notes[best]
            if note.get("document"):
                source = {"document": note["document"], "page": note.get("page") or ""}
        ranked.append((score, {
            "id": candidate["id"],
            "title": candidate["title"],
            "channel": candidate["channel"],
            "duration_seconds": int(candidate.get("duration_seconds") or 0),
            "views": int(candidate.get("views") or 0),
            "published_at": candidate.get("published_at") or "",
            "thumbnail": candidate["thumbnail"],
            "url": WATCH_URL + candidate["id"],
            # How well it matches the notes (the ranking also weighs language and popularity).
            "match": max(0, min(100, round(100 * notes_score))),
            "why": why,
            # The student's own sentence about the topic ("" when none names it).
            "quote": quote,
            "from": source,
        }))
    ranked.sort(key=lambda pair: -pair[0])
    return [item for _, item in ranked[:max(1, shown)]]


def warm(course, topics: list[str], language: str = "auto") -> None:
    """Search several topics at once (results cached), so a list of topics takes one search's time.

    Network only (no database): each search is a thread; failures are left to
    the caller's own ``suggest_videos`` call (which turns them into a search link).
    """
    from concurrent.futures import ThreadPoolExecutor

    subject = course_subject(course)
    jobs = []
    for topic in topics:
        topic = (topic or "").strip()[:120]
        if topic:
            lang = resolve_language(topic, language)
            jobs.append((build_query(topic, subject, lang), lang))
    if len(jobs) < 2:
        return
    with ThreadPoolExecutor(max_workers=min(4, len(jobs)), thread_name_prefix="yt-warm") as pool:
        futures = [pool.submit(fetch_candidates, query, lang) for query, lang in jobs]
        for future in futures:
            try:
                future.result()
            except Exception:  # noqa: BLE001 - see the docstring
                pass


def page_topics(document, page: int, limit: int = 6) -> list[str]:
    """The course concepts on one page of ``document``, in the order the page mentions them.

    Read with the tutor: "Videos on this" under "Summarise this page" searched YouTube for the
    button's words plus the course title ("Summarise this page Pattern recognition") while the
    page was a Bangla maths paper. The page's own concepts name its topic; a page that mentions
    none falls back to the concepts the map first found on it.
    """
    from apps.documents.models import DocumentPage

    from .extraction import MentionFinder
    from .models import Concept

    concepts = list(Concept.objects.filter(course_id=document.course_id).order_by("order", "id"))
    if not concepts:
        return []
    by_key = {c.key: c for c in concepts}
    text = (DocumentPage.objects.filter(document=document, page_number=page)
            .values_list("text", flat=True).first() or "")
    names: list[str] = []
    if text.strip():
        finder = MentionFinder({c.key: [c.key, *[a for a in (c.aliases or []) if isinstance(a, str)]]
                                for c in concepts})
        for key, _, _ in finder.find(text):
            name = by_key[key].name
            if name not in names:
                names.append(name)
    if not names:
        names = [c.name for c in concepts if c.source_document_id == document.id and c.source_page == page]
    return names[:limit]


def document_topic(document) -> str:
    """A document's title as a search topic ("Math_Model_Question_50marks.pdf" -> "Math Model Question")."""
    title = (getattr(document, "title", "") or getattr(document, "original_filename", "") or "").strip()
    title = re.sub(r"\.(?:pdf|pptx?|docx?|txt|md|png|jpe?g|webp)$", "", title, flags=re.I)
    words = [w for w in re.split(r"[\s_]+", title.replace(" - ", " ")) if w and not any(ch.isdigit() for ch in w)]
    return " ".join(words) or title


def suggest_videos(user, course, *, q: str = "", concept=None, language: str = "auto",
                   allow_api: bool = True, shown: int | None = None, page_topics: list[str] | None = None,
                   page_title: str = "") -> dict:
    """Video suggestions for a request or a concept of ``course``; never raises.

    Returns ``{query, topic, language, source, videos, search_url}`` where
    ``source`` is ``youtube`` (ranked videos) or ``search_link`` (just the
    "Search on YouTube" link: no key, switched off, over quota, offline, ...).

    ``page_topics`` (read with the tutor: :func:`page_topics` of the open page, ``page_title``
    its document's :func:`document_topic`): a request that only points at the page ("Summarise
    this page", "videos for this page", "videos are wrong") searches the page's first topic, in
    the page's language; the course title is left out - it says nothing about one page (a maths
    paper in a "Pattern recognition" course). The payload also lists ``topics`` to switch to.
    """
    from apps.ai_engine.reading import page_request_topic

    request_text = q or ""
    reading = page_topics is not None
    topic = (getattr(concept, "name", "") or "").strip() if concept is not None else ""
    own = ""
    if not topic and reading:
        own = video_topic(request_text) if page_request_topic(request_text) else ""
        topic = own or (page_topics[0] if page_topics else (page_title or "").strip())
    elif not topic:
        topic = video_topic(request_text)
    subject = "" if reading else course_subject(course)
    if not topic:
        topic = course_subject(course) or (getattr(course, "title", "") or "").strip() or "study"
    topic = topic[:120]
    if reading and not own and script_of(topic) == "bengali":
        language = "bn"  # the page's topic in Bangla: Bangla videos, whatever the chat's language
    else:
        language = resolve_language((own or request_text) if not reading or own else topic, language)
    query = build_query(topic, subject, language)
    result = {"query": query, "topic": topic, "language": language, "source": SEARCH_LINK, "videos": [],
              "search_url": search_url(query)}
    if reading:
        result["topics"] = list(page_topics or [])
    if not allow_api:
        return result
    # A topic read off the page is only a guess at what the student wants: when YouTube has
    # nothing for it (seen live: the single Bangla word "বহুপদী"), the page's next topics.
    attempts = [topic]
    if reading and not own and concept is None:
        attempts += [t for t in (page_topics or []) if t != topic][:2]
    for attempt in attempts:
        attempt_language = "bn" if script_of(attempt) == "bengali" and not own else language
        attempt_query = query if attempt == topic else build_query(attempt[:120], subject, attempt_language)
        try:
            candidates = fetch_candidates(attempt_query, attempt_language)
        except YouTubeUnavailable as exc:
            logger.info("Video suggestions as a search link (%s)", exc)
            return result
        except Exception:  # noqa: BLE001 - a search link, never an error
            logger.exception("Video suggestions failed")
            return result
        if not candidates:
            continue
        try:
            passages = notes_for(user, course, attempt)
            if concept is not None and getattr(concept, "description", ""):
                source = getattr(concept, "source_document", None)
                passages = [{"text": f"{concept.name}. {concept.description}",
                             "document": getattr(source, "title", "") if source else "",
                             "page": str(concept.source_page or "") if source else ""}] + passages
            shown = int(shown or getattr(settings, "VIDEO_SUGGESTIONS_SHOWN", 4))
            videos = rank(candidates, passages, topic=attempt, language=attempt_language, shown=shown,
                          course_df=course_df(user, course) if passages else None)
        except Exception:  # noqa: BLE001
            logger.exception("Ranking the video suggestions failed")
            return result
        if videos:
            result.update(query=attempt_query, topic=attempt[:120], language=attempt_language,
                          search_url=search_url(attempt_query), source=YOUTUBE, videos=videos)
            return result
    return result
