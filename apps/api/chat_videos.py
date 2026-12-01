"""Tutor chat turns that ask for YouTube videos (intent ``videos``).

"youtube video on LDA", "suggest classes on recursion", "ভিডিও দাও": the tutor
replies with a short sentence and video cards instead of a model answer. The
cards travel as an SSE ``{"videos": payload}`` event before ``done`` (and in
the non-streamed response), and are stored in the answer's
``Message.metadata["videos"]`` so the chat history shows them again. No model
is asked, so the turn is not one of the day's AI questions; YouTube's own
quota is guarded by the ``video_suggestions`` throttle and the search cache
(over the limit the student gets a "Search on YouTube" link, never an error).
"""

from __future__ import annotations

import json
import logging
import re
import time

from django.core.serializers.json import DjangoJSONEncoder
from django.db import transaction
from django.http import StreamingHttpResponse
from rest_framework import status
from rest_framework.response import Response

from apps.ai_engine.intents import VIDEOS, classify_intent, mentions_bangla, video_complaint, video_topic
from apps.chat.models import Message
from apps.learner.videos import (SEARCH_LINK, build_query, course_subject, document_topic, page_topics, search_url,
                                 suggest_videos)

from .serializers import MessageSerializer

logger = logging.getLogger("studymate.api")

#: Shown when even the reply could not be stored (never provider text).
_FAILED = {
    "en": "Sorry - I couldn't get video suggestions just now. Please try again.",
    "bn": "দুঃখিত - এখন ভিডিওর পরামর্শ আনা গেল না। আবার চেষ্টা করুন।",
}


def is_video_request(question: str) -> bool:
    return classify_intent(question).kind == VIDEOS


def _language(question: str, language: str) -> str:
    """The chat's answer language, or Bangla when the student asks for it ("in bangla")."""
    return "bn" if mentions_bangla(question) else ("bn" if language == "bn" else "en")


def _request_text(session, question: str, current: Message | None, reading=None) -> str:
    """The request, or - for "suggest me some videos" / "videos are wrong" - the question asked before it.

    In the reader a request without a topic of its own is about the open page (suggest_videos).
    """
    if reading is not None:
        return question
    if video_topic(question) and not video_complaint(question):
        return question
    previous = (Message.objects.filter(session=session, role=Message.Role.USER)
                .exclude(pk=getattr(current, "pk", None)).order_by("-created_at").first())
    if previous is not None and (video_topic(previous.content) or "").strip():
        return previous.content
    return question


def _fallback(course, q: str, language: str) -> dict:
    subject = course_subject(course)
    topic = video_topic(q) or subject or (course.title or "").strip() or "study"
    query = build_query(topic, subject, language)
    return {"query": query, "topic": topic, "language": language, "source": SEARCH_LINK, "videos": [],
            "search_url": search_url(query)}


def _page_args(reading) -> dict:
    """Read with the tutor: the open page's topics for :func:`suggest_videos` (nothing without it)."""
    if reading is None:
        return {}
    from apps.documents.models import Document

    document = Document.objects.filter(pk=reading.document_id).first()
    if document is None:
        return {}
    return {"page_topics": page_topics(document, int(reading.page)), "page_title": document_topic(document)}


def _suggestions(request, view, course, q: str, language: str, reading=None) -> dict:
    """The video list (a search link over the hourly limit or on any failure)."""
    from .views_videos import VideoSuggestionThrottle

    try:
        allowed = VideoSuggestionThrottle().allow_request(request, view)
    except Exception:  # noqa: BLE001 - a broken cache must not block the reply
        allowed = True
    try:
        return suggest_videos(request.user, course, q=q, language=language, allow_api=allowed, **_page_args(reading))
    except Exception:  # noqa: BLE001
        logger.exception("Video suggestions failed in the chat")
        return _fallback(course, q, language)


def reply_text(payload: dict, language: str, *, complaint: bool = False) -> str:
    """The sentence above the cards; after "videos are wrong" it starts with an apology."""
    text = _reply_text(payload, language)
    if not complaint:
        return text
    if language == "bn":
        return f"দুঃখিত। {text}"
    return f"Sorry about that. {text}"


def _reply_text(payload: dict, language: str) -> str:
    topic = (payload.get("topic") or "").strip() or ("এই বিষয়" if language == "bn" else "this topic")
    found = payload.get("source") != SEARCH_LINK and payload.get("videos")
    matched = found and any(v.get("why") for v in payload.get("videos") or [])
    if language == "bn":
        if not found:
            return f"এখন ভিডিওর তালিকা আনা যাচ্ছে না - “{topic}” YouTube-এ খুঁজে দেখুন:"
        if matched:
            return f"“{topic}” নিয়ে কিছু ভিডিও, যেগুলো আপনার নোটের সাথে মেলে:"
        return f"“{topic}” নিয়ে কিছু ভিডিও:"
    if not found:
        return f"I can't load video suggestions right now - here is a YouTube search for “{topic}”:"
    if matched:
        return f"Here are videos on {topic} that match your notes:"
    return f"Here are videos on {topic}:"


def _store_reply(view, session, question: str, payload: dict, text: str, *, language: str, style: str,
                 started: float, extra: dict | None = None) -> Message:
    extra = extra or {}
    with transaction.atomic():
        message = Message.objects.create(
            session=session,
            role=Message.Role.ASSISTANT,
            content=text,
            # A reply, not an answer from the material: no citations, no check.
            answer_status=Message.AnswerStatus.CONVERSATION,
            answer_style=style,
            language=language,
            latency_ms=int((time.perf_counter() - started) * 1000),
            metadata={"intent": VIDEOS, "videos": payload, **extra},
        )
        session.title = session.title if session.title != "New chat" else view._make_title(question)
        session.save(update_fields=["title", "updated_at"])
    return message


def _user_message(session, question: str, language: str) -> Message:
    with transaction.atomic():
        return Message.objects.create(session=session, role=Message.Role.USER, content=question, language=language)


def answer(view, request, session, course, question: str, language: str, style: str, reading=None) -> Response:
    """The non-streamed turn (``POST /api/chats/<id>/ask/``)."""
    started = time.perf_counter()
    language = _language(question, language)
    user_message = _user_message(session, question, language)
    payload = _suggestions(request, view, course, _request_text(session, question, user_message, reading), language,
                           reading)
    text = reply_text(payload, language, complaint=video_complaint(question))
    try:
        message = _store_reply(view, session, question, payload, text, language=language, style=style,
                               started=started, extra={"reading": reading.metadata()} if reading else None)
    except Exception:  # noqa: BLE001
        logger.exception("Storing the video reply failed")
        user_message.delete()
        return Response({"error": {"code": "videos_failed", "message": _FAILED[language]}},
                        status=status.HTTP_503_SERVICE_UNAVAILABLE)
    return Response({
        "question": MessageSerializer(user_message).data,
        "answer": MessageSerializer(message).data,
        "session_id": str(session.id),
        "not_found": False,
        "web_search_available": False,
        "retrieval_query": None,
        "videos": payload,
    }, status=status.HTTP_200_OK)


def _sse(payload: dict) -> str:
    return f"data: {json.dumps(payload, cls=DjangoJSONEncoder, ensure_ascii=False)}\n\n"


def answer_stream(view, request, session, course, question: str, language: str, style: str, reading=None):
    """The streamed turn: reply tokens, ``{"videos": ...}``, then ``done``.

    ``reading``: asked from the reader - a request without a topic of its own ("videos for this
    page", "videos are wrong") is about the open page's topics.
    """
    started = time.perf_counter()
    language = _language(question, language)
    user_message = _user_message(session, question, language)

    def stream():
        try:
            payload = _suggestions(request, view, course, _request_text(session, question, user_message, reading),
                                   language, reading)
            text = reply_text(payload, language, complaint=video_complaint(question))
            for token in re.findall(r"\S+\s*", text):
                yield _sse({"token": token, "delta": token})
            message = _store_reply(view, session, question, payload, text, language=language, style=style,
                                   started=started, extra={"reading": reading.metadata()} if reading else None)
            yield _sse({"videos": payload})
            yield _sse({
                "done": True,
                "question": MessageSerializer(user_message).data,
                "answer": MessageSerializer(message).data,
                "session_id": str(session.id),
                "not_found": False,
                "web_search_available": False,
                "verifying": False,
                "retrieval_query": None,
            })
        except Exception:  # noqa: BLE001
            logger.exception("Streaming the video reply failed")
            try:
                user_message.delete()
            except Exception:  # noqa: BLE001
                pass
            yield _sse({"error": {"code": "videos_failed", "message": _FAILED[language]}})

    response = StreamingHttpResponse(stream(), content_type="text/event-stream")
    response["Cache-Control"] = "no-cache"
    response["X-Accel-Buffering"] = "no"
    return response
