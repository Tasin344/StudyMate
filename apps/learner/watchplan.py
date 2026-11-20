"""The watch plan: a few short videos for the concepts that cost the student marks.

A course-wide video list would be YouTube search inside the app. The plan
instead uses what only StudyMate knows: the concepts the student keeps
missing (quiz answers in the learner model), the concepts that carry marks
(the exam forecast) and the student's notes. It picks a handful of concepts,
one video each (ranked against the notes, :mod:`apps.learner.videos`), says
why each is there, finds the minute of the video that explains the concept
(from its captions) and ends every item with a three-question check whose
result updates mastery. See docs/superpowers/specs/2026-11-20-watch-plan-design.md.
"""

from __future__ import annotations

import logging
import re
from collections import Counter
from dataclasses import dataclass
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from apps.documents.youtube import TranscriptUnavailable, fetch_youtube_segments

from . import bkt, services
from .models import Concept, ConceptMastery, MasteryEvent, WatchItem, WatchPlan
from .videos import WATCH_URL, notes_for, suggest_videos, warm

logger = logging.getLogger(__name__)

#: Order of the reasons in a plan: what the student got wrong first.
KINDS = ("missed", "exam", "weak", "start")
#: Below this mastery a practised concept is "weak" (the knowledge map's band).
WEAK_BELOW = 0.4
#: Alternatives kept per item ("Another video").
ALTERNATIVES = 2
#: Questions in the check after a video.
CHECK_QUESTIONS = 3
#: Candidates looked at per topic (from the one search; no extra quota).
LOOKED_AT = 6
#: A video this close to the notes is kept even when its title does not name the topic.
CLOSE_MATCH = 70
#: A topic named by short acronyms only ("AI", "OS") is in countless unrelated titles: it needs this much more.
ACRONYM_MARGIN = 15
#: Longer videos (talks, full lectures) go behind the short ones; the plan is meant to be quick.
LONG_SECONDS = 25 * 60
LONG_PENALTY = 15


@dataclass
class Topic:
    concept: Concept
    kind: str
    missed: int = 0
    risk_marks: float = 0.0
    mastery: float | None = None


# ---------------------------------------------------------------------------
# Which concepts
# ---------------------------------------------------------------------------
def _exam_risk(user, course) -> dict:
    """``{concept id: marks at risk}`` from the exam forecast (empty without past papers)."""
    from .forecast import build_forecast

    try:
        forecast = build_forecast(user, course, relink=False)
    except Exception:  # noqa: BLE001 - the plan works without the forecast
        logger.warning("Watch plan without the exam forecast", exc_info=True)
        return {}
    floor = float(getattr(settings, "WATCH_PLAN_MIN_RISK_MARKS", 1.0))
    return {row["id"]: float(row["risk_marks"]) for row in forecast.get("concepts") or []
            if float(row.get("risk_marks") or 0) >= floor}


def pick_topics(user, course, *, limit: int) -> list[Topic]:
    """The concepts that most need a video, best first; mastered concepts are left out."""
    concepts = list(Concept.objects.filter(course=course).select_related("source_document").order_by("order", "pk"))
    if not concepts or limit <= 0:
        return []
    mastery = {row.concept_id: row for row in ConceptMastery.objects.filter(user=user, concept__course=course)}
    since = timezone.now() - timedelta(days=int(getattr(settings, "WATCH_PLAN_MISS_DAYS", 30)))
    misses = Counter(
        MasteryEvent.objects.filter(user=user, concept__course=course, score__lt=0.5, occurred_at__gte=since)
        .values_list("concept_id", flat=True)
    )
    risk = _exam_risk(user, course)
    topics = []
    for concept in concepts:
        state = mastery.get(concept.pk)
        p = float(state.probability) if state is not None and state.evidence_count else None
        if p is not None and p >= bkt.MASTERED:
            continue
        missed, marks = misses.get(concept.pk, 0), risk.get(concept.pk, 0.0)
        if missed:
            kind = "missed"
        elif marks:
            kind = "exam"
        elif p is not None:
            kind = "weak"
        else:
            kind = "start"
        topics.append(Topic(concept=concept, kind=kind, missed=missed, risk_marks=marks, mastery=p))
    topics.sort(key=lambda t: (KINDS.index(t.kind), -t.missed, -t.risk_marks,
                               t.mastery if t.mastery is not None else 1.0, t.concept.order, t.concept.pk))
    return topics[:limit]


def _teaches(video: dict, topic: str, min_match: int) -> bool:
    """The video is about the topic: its title names it and it matches the notes, or it matches them closely."""
    match = int(video.get("match") or 0)
    if match >= CLOSE_MATCH:
        return True
    stems = [_stem(w) for w in _words(topic) if w not in _STOP]
    if stems and all(len(stem) <= 2 for stem in stems):
        min_match += ACRONYM_MARGIN
    words = _words(video.get("title", ""))
    return match >= min_match and bool(stems) and all(_hits(stem, words) for stem in stems)


def _reason(topic: Topic) -> dict:
    reason: dict[str, object] = {"kind": topic.kind}
    if topic.missed:
        reason["missed"] = topic.missed
    if topic.risk_marks:
        reason["marks"] = round(topic.risk_marks, 1)
    if topic.mastery is not None:
        reason["mastery"] = round(topic.mastery, 2)
    return reason


# ---------------------------------------------------------------------------
# Building the plan
# ---------------------------------------------------------------------------
def build_plan(user, course, *, language: str = "auto") -> WatchPlan:
    """(Re)build the student's plan for ``course``; a bounded number of YouTube searches."""
    size = max(1, int(getattr(settings, "WATCH_PLAN_SIZE", 4)))
    extra = max(0, int(getattr(settings, "WATCH_PLAN_EXTRA_SEARCHES", 3)))
    min_match = int(getattr(settings, "WATCH_PLAN_MIN_MATCH", 40))
    prior = services.params_for(course).p_init
    topics = pick_topics(user, course, limit=size + extra)
    items = []
    used: set = set()
    warmed = 0
    for index, topic in enumerate(topics):
        if len(items) >= size:
            break
        if index >= warmed:
            # The searches still needed run together (a new search takes 5-10 s through the proxy).
            batch = topics[index:index + size - len(items)]
            warm(course, [t.concept.name for t in batch], language)
            warmed = index + len(batch)
        found = suggest_videos(user, course, concept=topic.concept, language=language, shown=LOOKED_AT)
        found_any = bool(found.get("videos"))
        videos = [v for v in found.get("videos") or [] if _teaches(v, topic.concept.name, min_match)]
        videos.sort(key=lambda v: -(int(v.get("match") or 0)
                                    - (LONG_PENALTY if int(v.get("duration_seconds") or 0) > LONG_SECONDS else 0)))
        # A video already in the plan goes last (it stays when it is the only one: another minute of it).
        videos.sort(key=lambda v: v.get("id") in used)
        if videos:
            used.add(videos[0].get("id"))
        if found_any and not videos:
            # The videos are about something else: a name from the student's own
            # material ("StudyMate AI", "Study materials"), not a topic YouTube teaches.
            logger.info("Watch plan: no video teaches %r (best match %s%%)", topic.concept.name,
                        found["videos"][0].get("match"))
            continue
        items.append(WatchItem(
            concept=topic.concept, topic=topic.concept.name[:150], position=len(items), reason=_reason(topic),
            video=videos[0] if videos else None, alternatives=videos[1:1 + ALTERNATIVES],
            search_url=str(found.get("search_url") or "")[:500],
            mastery_before=topic.mastery if topic.mastery is not None else prior,
        ))
    with transaction.atomic():
        plan, _ = WatchPlan.objects.select_for_update().get_or_create(user=user, course=course,
                                                                     defaults={"language": language})
        plan.language = language
        plan.save(update_fields=["language", "updated_at"])
        # A topic still in the plan keeps its progress (and the moment, for the same video).
        previous = {old.concept_id: old for old in plan.items.all() if old.concept_id}
        for item in items:
            item.plan = plan
            old = previous.get(item.concept_id)
            if old is None:
                continue
            item.status, item.watched_at, item.check_quiz_id = old.status, old.watched_at, old.check_quiz_id
            if old.mastery_before is not None:
                item.mastery_before = old.mastery_before
            if old.video and item.video and old.video.get("id") == item.video.get("id"):
                item.moment = old.moment
        plan.items.all().delete()
        WatchItem.objects.bulk_create(items)
    return plan


# ---------------------------------------------------------------------------
# Progress
# ---------------------------------------------------------------------------
def mark_watched(item: WatchItem) -> WatchItem:
    if item.status != WatchItem.Status.WATCHED:
        item.status = WatchItem.Status.WATCHED
        item.watched_at = timezone.now()
        item.save(update_fields=["status", "watched_at"])
    return item


def swap(item: WatchItem) -> WatchItem:
    """Show the next alternative video (the current one goes to the end of the list)."""
    if not item.alternatives or not item.video:
        return item
    item.video, item.alternatives = item.alternatives[0], [*item.alternatives[1:], item.video]
    item.moment = None
    item.save(update_fields=["video", "alternatives", "moment"])
    return item


def start_check(user, item: WatchItem) -> dict:
    """A three-question check on the item's concept (the repair session); raises RepairUnavailable."""
    if item.concept is None:
        raise services.RepairUnavailable(None)
    session = services.create_repair_session(user, item.concept, questions=CHECK_QUESTIONS)
    if session.get("quiz") is not None:
        item.check_quiz = session["quiz"]
        item.save(update_fields=["check_quiz"])
    mark_watched(item)
    return session


def watch_url(item: WatchItem) -> str:
    if not item.video:
        return ""
    url = WATCH_URL + str(item.video.get("id") or "")
    moment = item.moment or {}
    if moment.get("found") and int(moment.get("start") or 0) > 0:
        url += f"&t={int(moment['start'])}s"
    return url


def item_payload(item: WatchItem, *, mastery_now=None, attempt=None) -> dict:
    check = None
    if attempt is not None:
        check = {"correct": attempt.correct_count, "total": attempt.question_count,
                 "percentage": round(float(attempt.percentage), 1)}
    return {
        "id": item.pk,
        "concept": item.concept_id,
        "topic": item.topic,
        "position": item.position,
        "reason": item.reason,
        "video": item.video,
        "alternatives": len(item.alternatives or []),
        "search_url": item.search_url,
        "watch_url": watch_url(item),
        "moment": item.moment,
        "status": "checked" if check else item.status,
        "check": check,
        "check_quiz": str(item.check_quiz_id) if item.check_quiz_id else None,
        "mastery_before": item.mastery_before,
        "mastery_now": mastery_now,
    }


def _latest_attempts(user, quiz_ids) -> dict:
    from apps.quizzes.models import QuizAttempt

    latest = {}
    for attempt in QuizAttempt.objects.filter(user=user, quiz_id__in=quiz_ids).order_by("completed_at"):
        latest[attempt.quiz_id] = attempt
    return latest


def items_payload(plan: WatchPlan, items) -> list[dict]:
    items = list(items)
    concept_ids = [item.concept_id for item in items if item.concept_id]
    now = {row.concept_id: float(row.probability)
           for row in ConceptMastery.objects.filter(user=plan.user, concept_id__in=concept_ids)}
    attempts = _latest_attempts(plan.user, [item.check_quiz_id for item in items if item.check_quiz_id])
    return [item_payload(item, mastery_now=now.get(item.concept_id), attempt=attempts.get(item.check_quiz_id))
            for item in items]


def plan_payload(plan: WatchPlan) -> dict:
    items = items_payload(plan, plan.items.order_by("position"))
    seconds = sum(int((item["video"] or {}).get("duration_seconds") or 0) for item in items)
    return {
        "id": plan.pk,
        "course": str(plan.course_id),
        "language": plan.language,
        "updated_at": plan.updated_at.isoformat(),
        "items": items,
        "progress": {"done": sum(1 for item in items if item["status"] != WatchItem.Status.TODO),
                     "total": len(items), "minutes": round(seconds / 60)},
    }


def topics_payload(user, course, plan: WatchPlan | None) -> list[dict]:
    """Every concept of the course, for "Browse all topics" (no searches until one is opened)."""
    mastery = {row.concept_id: row for row in ConceptMastery.objects.filter(user=user, concept__course=course)}
    planned = set(plan.items.values_list("concept_id", flat=True)) if plan else set()
    topics = []
    for concept in Concept.objects.filter(course=course).order_by("order", "pk"):
        state = mastery.get(concept.pk)
        practised = bool(state and state.evidence_count)
        topics.append({"id": concept.pk, "name": concept.name, "in_plan": concept.pk in planned,
                       "mastery": round(float(state.probability), 2) if practised else None})
    return topics


# ---------------------------------------------------------------------------
# The minute that explains the concept
# ---------------------------------------------------------------------------
_WORD_RE = re.compile(r"[^\W_]+(?:'[^\W_]+)?", re.UNICODE)
_STOP = frozenset("""
a an and are as at be been but by can do does for from has have how i if in into is it its just let like
me more most my no not now of on one or our so some such than that the their them then there these they
this those to too up us very was we were what when where which while who why will with would you your
also about again because before being both each few get got here many much need only other over same
see should still take then thing things through under until use used using want way well
""".split())
#: Seconds without the concept before an explanation is taken to have ended.
_GAP_SECONDS = 45.0
#: Caption lines (about the concept) that make an explanation rather than a passing mention.
_EXPLANATION_LINES = 3
#: Caption lines this close count together for the concept's name.
_NEAR_SECONDS = 10.0
#: An explanation that starts this early starts at 0:00.
_SNAP_SECONDS = 10.0
_QUOTE_CHARS = 160


#: "Photosystem II" is "photosystem 2" or "two" in captions (single-letter "i"/"v" stay words there).
_NUMBERS = {"ii": "2", "iii": "3", "iv": "4", "vi": "6", "vii": "7", "viii": "8", "ix": "9",
            "one": "1", "two": "2", "three": "3", "four": "4", "five": "5", "six": "6", "seven": "7",
            "eight": "8", "nine": "9", "ten": "10"}
_TOPIC_NUMBERS = {**_NUMBERS, "i": "1", "v": "5", "x": "10"}


def _words(text: str, numbers: dict = _NUMBERS) -> list[str]:
    words = [w.casefold() for w in _WORD_RE.findall(text or "")]
    return [numbers.get(w, w) for w in words]


def _with_joined(words: list[str]) -> list[str]:
    """The words plus each pair written together ("photo system" also reads "photosystem")."""
    return words + [a + b for a, b in zip(words, words[1:])]


_SUFFIXES = ("ations", "ation", "ings", "ing", "ions", "ion", "ives", "ive", "ers", "er", "es", "ed", "s")


def _stem(word: str) -> str:
    """"scheduling" -> "schedul" (names "scheduler"), "recursion" -> "recurs" ("recursive")."""
    for suffix in _SUFFIXES:
        if word.endswith(suffix) and len(word) - len(suffix) >= 4:
            return word[:-len(suffix)]
    return word


def _hits(stem: str, words: list[str]) -> bool:
    return any(w == stem or (len(stem) >= 4 and w.startswith(stem)) for w in words)


def moment_in(segments: list[dict], *, topic: str, notes: list[str], title: str = "") -> dict | None:
    """``{found, start, end, quote}`` for the part of a video that explains ``topic``, or None.

    A caption line names the concept when it has all its words (stems: "recursive"
    names "Recursion"); lines with words of the student's notes about it keep an
    explanation going. The best run of such lines - no gap over ``_GAP_SECONDS``
    - that names the concept wins; it starts at the first line naming it.
    """
    topic_stems = [_stem(w) for w in _words(topic, _TOPIC_NUMBERS) if w not in _STOP]
    # The concept as the video names it: "Embedding Generation" is "embedding model" in its title,
    # and the video never says "generation". A word the video does say stays required.
    named = [stem for stem in topic_stems if _hits(stem, _words(title))]
    if named and len(named) < len(topic_stems):
        spoken = _words(" ".join(segment.get("text", "") for segment in segments))
        topic_stems = [stem for stem in topic_stems if stem in named or _hits(stem, spoken)]
    if not segments or not topic_stems:
        return None
    note_counts = Counter(w for note in notes for w in _words(note)
                          if len(w) >= 4 and w not in _STOP and not any(_hits(s, [w]) for s in topic_stems))
    note_stems = {_stem(w) for w, _ in note_counts.most_common(12)}
    scored = []
    lines = [_with_joined(_words(segment.get("text", ""))) for segment in segments]
    for index, segment in enumerate(segments):
        words = lines[index]
        present = sum(1 for stem in topic_stems if _hits(stem, words))
        # Captions split phrases ("proof of" / "work"): the neighbouring lines count for the name.
        near = [w for j in (index - 1, index, index + 1) if 0 <= j < len(segments)
                and abs(float(segments[j]["start"]) - float(segment["start"])) <= _NEAR_SECONDS for w in lines[j]]
        anchor = present > 0 and all(_hits(stem, near) for stem in topic_stems)
        notes_hit = sum(1 for stem in note_stems if _hits(stem, words))
        score = (3.0 if anchor else float(present)) + 0.5 * min(notes_hit, 3)
        scored.append((segment, score, anchor))
    runs, current, last_end = [], [], None
    for segment, score, anchor in scored:
        if score < 1.0:
            continue
        if current and float(segment["start"]) - last_end > _GAP_SECONDS:
            runs.append(current)
            current = []
        current.append((segment, score, anchor))
        last_end = float(segment.get("end") or segment["start"])
    if current:
        runs.append(current)
    candidates = []
    for run in runs:
        first = next((i for i, (_, _, anchor) in enumerate(run) if anchor), None)
        if first is not None:
            run = run[first:]
            candidates.append((sum(score for _, score, _ in run), run))
    if not candidates:
        return None
    # Where the concept is introduced: the first run long enough to be an explanation (not a
    # passing mention), rather than a denser recap later; without one, the best run.
    explained = [run for _, run in candidates if len(run) >= _EXPLANATION_LINES]
    run = explained[0] if explained else max(candidates, key=lambda pair: pair[0])[1]
    start = float(run[0][0]["start"])
    end = max(float(seg.get("end") or seg["start"]) for seg, _, _ in run)
    quote = " ".join(seg["text"] for seg, _, _ in run[:3])
    if len(quote) > _QUOTE_CHARS:
        quote = quote[:_QUOTE_CHARS].rsplit(" ", 1)[0] + "…"
    return {"found": True, "start": 0 if start <= _SNAP_SECONDS else int(start), "end": int(round(end)),
            "quote": quote}


def find_moment(item: WatchItem) -> dict:
    """The item's moment, found once per video; raises TranscriptUnavailable when YouTube is out of reach."""
    if item.moment is not None:
        return item.moment
    if not item.video:
        return {"found": False}
    try:
        segments = fetch_youtube_segments(str(item.video.get("id") or ""))
    except TranscriptUnavailable as exc:
        if exc.code != "no_captions":
            raise
        segments = None
    language = caption_language(segments) if segments else None
    if segments is None:
        moment = {"found": False, "no_captions": True}
    elif language not in (None, "en", "bn"):
        # An English title over Hindi speech: say so, so the student can pick another video.
        moment = {"found": False, "language": language}
    else:
        plan = item.plan
        notes = [p["text"] for p in notes_for(plan.user, plan.course, item.topic)[:6]] if item.topic else []
        if item.concept is not None and item.concept.description:
            notes.append(item.concept.description)
        moment = (moment_in(segments, topic=item.topic, notes=notes, title=str(item.video.get("title") or ""))
                  or {"found": False})
    item.moment = moment
    item.save(update_fields=["moment"])
    return moment


#: Unicode ranges of the scripts captions come in (Latin is English for this purpose).
_SCRIPTS = (("hi", "\u0900", "\u097f"), ("bn", "\u0980", "\u09ff"), ("ur", "\u0600", "\u06ff"),
            ("ta", "\u0b80", "\u0bff"), ("te", "\u0c00", "\u0c7f"))


def caption_language(segments: list[dict]) -> str | None:
    """"en", "bn", "hi", "ur", "ta", "te" or "other" by the script of most letters; None without text."""
    counts: Counter = Counter()
    for segment in segments[:400]:
        for char in segment.get("text", ""):
            if not char.isalpha():
                continue
            if char.isascii():
                counts["en"] += 1
                continue
            code = next((name for name, low, high in _SCRIPTS if low <= char <= high), "other")
            counts[code] += 1
    if not counts:
        return None
    return counts.most_common(1)[0][0]


def clock(seconds: int) -> str:
    """2:14, 1:02:03."""
    seconds = max(0, int(seconds))
    hours, rest = divmod(seconds, 3600)
    minutes, secs = divmod(rest, 60)
    return f"{hours}:{minutes:02d}:{secs:02d}" if hours else f"{minutes}:{secs:02d}"
