"""Chat endpoints: the AI tutor, citations, feedback and the web fallback."""

from __future__ import annotations

import json
import logging
import re
import time

from django.conf import settings
from django.db import transaction
from django.core.serializers.json import DjangoJSONEncoder
from django.http import StreamingHttpResponse
from django.db.models import Count, Q
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from apps.ai_engine.exceptions import AIEngineError
from apps.ai_engine.followup import is_follow_up
from apps.ai_engine.intents import SMALLTALK, classify_intent
from apps.ai_engine.language import answer_language
from apps.ai_engine.prompts import contains_injection
from apps.ai_engine.rag import (
    NOT_FOUND_MARKER,
    PROMPT_VERSION,
    RAGService,
    SearchResult,
    TutorAnswer,
    _build_trace,
    _looks_like_refusal,
    safety_report,
)
from apps.ai_engine.verification import check_tutor_answer
from apps.ai_engine.web_search import search_web
from apps.chat.models import ChatSession, Citation, Message, MessageFeedback
from apps.core.models import UsageEvent
from apps.core.usage import (
    QUESTION,
    UsageCollector,
    current_collector,
    enforce_quota,
    record_ai_usage,
    record_unattributed_usage,
)

from . import chat_code, chat_context, chat_reading, chat_solve, chat_videos, chat_web
from .streaming import cut_off_note, stream_whole
from .exceptions import ai_error_message
from .permissions import IsOwnerOrAdmin
from .serializers import (
    AskQuestionSerializer,
    ChatSessionDetailSerializer,
    ChatSessionSerializer,
    MessageFeedbackSerializer,
    MessageSerializer,
    WebSearchRequestSerializer,
)
from .throttling import AIRateLimitThrottle, ChatRateThrottle
from .views_ai import QuotaGuardMixin

logger = logging.getLogger("studymate.api")

_ANSWER_STYLES = tuple(ChatSession.AnswerStyle.values)


def _message_metadata(safety: dict) -> dict:
    """The per-answer flags exposed to the client in ``Message.metadata``."""
    return {
        "injection_detected": bool(safety.get("injection_detected")),
        "injection_signals": list(safety.get("injection_signals") or []),
        "flagged_passages": list(safety.get("flagged_passages") or []),
    }


class _SkipUsage(Exception):
    """Raised inside the usage block to skip recording (small talk)."""


def _should_verify(status_value: str, style: str) -> bool:
    """Is this answer checked sentence by sentence against the material?

    Refusals and web answers make no claims about the material, and hints
    are guiding questions rather than claims.
    """
    return (
        bool(getattr(settings, "TUTOR_VERIFY_ENABLED", True))
        and status_value == Message.AnswerStatus.GROUNDED
        and style != ChatSession.AnswerStyle.HINT
    )


def _check_metadata(check) -> dict:
    """The verification report and strict-mode note stored on the message."""
    data: dict = {}
    if check.verification is not None:
        data["verification"] = check.verification
    if check.strict is not None:
        data["strict"] = check.strict
    return data


def _turn_metadata(query: dict | None, plan: dict | None) -> dict:
    """The bilingual search query and the hint plan stored on the answer."""
    data: dict = {}
    if query and query.get("text"):
        data["retrieval_query"] = query
    if plan and plan.get("concepts"):
        data["hint"] = plan
    return data


def _hint_plan(user, course, style: str, question: str, understanding=None) -> dict | None:
    """In hint mode: the concepts asked about, their mastery and the hint depth."""
    if style != ChatSession.AnswerStyle.HINT:
        return None
    try:
        from apps.learner.hinting import hint_plan

        translated = getattr(understanding, "translated", "") or ""
        return hint_plan(user, course, f"{question} {translated}".strip())
    except Exception:  # noqa: BLE001 - hints work without the learner model
        logger.warning("Could not plan the hint from the learner model", exc_info=True)
        return None


def _record_hint(user, course, plan: dict | None) -> None:
    """A hint request is weak evidence the student is stuck on its concepts (never raises)."""
    if not (plan and plan.get("concepts")):
        return
    try:
        from apps.learner.hinting import record_hint_request

        record_hint_request(user, course, plan)
    except Exception:  # noqa: BLE001
        logger.warning("Could not record the hint request", exc_info=True)


def _event_metadata(status_value: str, similarity: float, safety: dict) -> dict:
    return {
        "status": status_value,
        "similarity": similarity,
        "injection_detected": bool(safety.get("injection_detected")),
        "injection_score": safety.get("injection_score", 0.0),
        "injection_signals": list(safety.get("injection_signals") or []),
    }


class ChatSessionViewSet(QuotaGuardMixin, viewsets.ModelViewSet):
    """Manage chat sessions and ask the tutor questions."""

    serializer_class = ChatSessionSerializer
    permission_classes = [IsAuthenticated, IsOwnerOrAdmin]

    def get_queryset(self):
        queryset = (
            ChatSession.objects.filter(user=self.request.user)
            .select_related("course", "document")
            .annotate(
                # The annotation is prefixed because ``message_count`` is a
                # property on the model and a property shadows an
                # annotation of the same name.
                questions_annotated=Count(
                    "messages",
                    filter=Q(messages__role=Message.Role.USER),
                    distinct=True,
                ),
            )
            # An aggregate annotation drops the ordering of the model, so
            # it is set again: a paginated list without an order is not
            # stable from one page to the next.
            .order_by("-updated_at")
        )

        course_id = self.request.query_params.get("course")
        if course_id:
            queryset = queryset.filter(course_id=course_id)

        document_id = self.request.query_params.get("document")
        if document_id:
            # Read with the tutor: the chat of one document (apps/api/chat_reading.py).
            try:
                import uuid

                queryset = queryset.filter(document_id=uuid.UUID(str(document_id)))
            except ValueError:
                queryset = queryset.none()

        if self.request.query_params.get("archived") == "true":
            queryset = queryset.filter(is_archived=True)

        return queryset

    def get_serializer_class(self):
        if self.action == "retrieve":
            return ChatSessionDetailSerializer
        return ChatSessionSerializer

    def perform_create(self, serializer):
        serializer.save(user=self.request.user)

    @action(detail=False, methods=["post"], url_path="reading")
    def reading(self, request):
        """Read with the tutor: the student's chat for one document (found, or made and titled)."""
        return chat_reading.document_chat(request)

    @action(detail=True, methods=["post"], throttle_classes=[ChatRateThrottle, AIRateLimitThrottle])
    def ask(self, request, pk=None):
        """Ask the AI tutor a question about the course material."""
        session = self.get_object()
        serializer = AskQuestionSerializer(data=request.data, context={"request": request})
        serializer.is_valid(raise_exception=True)

        data = serializer.validated_data
        question = data["question"]
        course = data["course"]

        # The question must belong to the same course as the session.
        if course.id != session.course_id:
            return Response(
                {
                    "error": {
                        "code": "course_mismatch",
                        "message": "That course does not match this chat session.",
                    }
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        raw_style = request.data.get("answer_style")
        raw_language = request.data.get("language")
        if raw_style is not None and raw_style not in _ANSWER_STYLES:
            return Response(
                {
                    "error": {
                        "code": "invalid_style",
                        "message": f"answer_style must be one of: {', '.join(_ANSWER_STYLES)}.",
                    }
                },
                status=status.HTTP_400_BAD_REQUEST,
            )
        if raw_language is not None and raw_language not in {"en", "bn", "auto"}:
            return Response(
                {
                    "error": {
                        "code": "invalid_language",
                        "message": "language must be one of: en, bn, auto.",
                    }
                },
                status=status.HTTP_400_BAD_REQUEST,
            )
        style = raw_style or session.answer_style
        # The question's language (Bangla/Banglish -> Bangla) unless the student chose one.
        language = answer_language(question, raw_language, session.language)

        # Read with the tutor: the document and page open in the reader (chat_reading.py).
        reading, refused = chat_reading.context_for(request.user, session, data)
        if refused is not None:
            return refused

        # "hi", "thanks", a crisis message, "?", "how do I upload a PDF?" (conversation.py): a template
        # reply - never diverted to videos or solving, never refused for the day's quota.
        talk = classify_intent(question).kind == SMALLTALK
        work = "" if talk else chat_code.work_kind(question)
        if work:
            # Pasted code, "Write BFS in Python", "differentiate x^3 + 2x": worked out by the model (chat_code.py).
            return chat_code.answer(self, request, session, course, question, language, style, work)
        if not talk and chat_videos.is_video_request(question):
            # "youtube video on LDA": video cards, no model - not one of the day's AI questions.
            # In the reader: the open page's topics ("videos for this page", "videos are wrong").
            return chat_videos.answer(self, request, session, course, question, language, style, reading=reading)
        if not talk and chat_solve.is_solve_request(question):
            # "solve the questions of the attached PDF": the model reads the paper itself (in the
            # reader: the open one).
            return chat_solve.answer(self, request, session, course, question, language, style, reading=reading)

        # The quota is checked before anything is stored or any model runs.
        if not talk:
            enforce_quota(request.user, QUESTION)

        service = RAGService()
        # "explain it more simply", "and NADPH?": the question that stands on its own (chat_context.py).
        follow = (chat_context.resolve(session, question, client=service.client)
                  if not talk and not chat_reading.about_open_page(reading, question) else None)
        if follow is not None and follow.after_solution:
            # "explain the second step again": back to the paper and the worked solution.
            return chat_solve.answer(self, request, session, course, question, language, style, follow_up=follow,
                                     reading=reading)
        asked = follow.standalone if follow is not None else question
        if not talk and chat_solve.reader_solves(reading, asked):
            # A question about a paper open in the reader: the model reads its open pages (chat_solve.py).
            return chat_solve.answer(self, request, session, course, question, language, style, reading=reading,
                                     standalone=asked)

        # Persist the student's question in a short transaction so the DB
        # lock is released before the (slow) model call below.
        with transaction.atomic():
            user_message = Message.objects.create(
                session=session,
                role=Message.Role.USER,
                content=question,
                language=language,
            )

        used_web_fallback = False
        web_args = {"strict": session.strict_mode, "requested": data.get("web_search", False),
                    "allow": data.get("allow_web_search", False)}
        web_plan = chat_web.with_english_query(service, chat_web.plan(asked, **web_args), question=asked, **web_args)

        try:
            understanding = plan = None
            if web_plan.explicit:
                # "search the web and tell me ...": the web answers, not the material.
                answer = TutorAnswer(
                    answer="", status="not_found",
                    safety=safety_report(contains_injection(question), []),
                )
            else:
                if style == ChatSession.AnswerStyle.HINT:
                    understanding = service.understand(
                        asked, course_id=str(course.id),
                        index=service.lexical_index(str(request.user.id), str(course.id)),
                    )
                    plan = _hint_plan(request.user, course, style, asked, understanding)
                answer = service.answer_question(
                    asked,
                    user_id=str(request.user.id),
                    course_id=str(course.id),
                    answer_style=style,
                    language=language,
                    hint_depth=plan,
                    understanding=understanding,
                    reading=reading,
                )
        except AIEngineError as exc:
            user_message.delete()
            logger.exception("Tutor failed")
            return Response(
                {"error": {"code": "ai_error", "message": ai_error_message(exc)}},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )
        except Exception as exc:  # noqa: BLE001
            user_message.delete()
            logger.exception("Tutor failed")
            raise

        # The web, outside any transaction: an explicit request, or a question
        # the material does not answer (see apps/api/chat_web.py).
        final_content = answer.answer
        final_status = answer.status
        final_web_results = answer.web_results
        web_meta: dict = {}
        if answer.is_not_found:
            if web_plan.searches:
                try:
                    outcome = chat_web.answer(service, web_plan, language=language)
                except AIEngineError as exc:
                    user_message.delete()
                    logger.exception("Tutor web answer failed")
                    return Response(
                        {"error": {"code": "ai_error", "message": ai_error_message(exc)}},
                        status=status.HTTP_503_SERVICE_UNAVAILABLE,
                    )
                web_meta = chat_web.metadata(web_plan, outcome)
                if outcome.answered:
                    final_status = Message.AnswerStatus.WEB_SOURCE
                    final_content = outcome.content
                    final_web_results = outcome.results
                    used_web_fallback = True
                else:
                    final_content = chat_web.not_found_message(web_plan, language, searched=True)
            else:
                final_content = chat_web.not_found_message(web_plan, language)
                web_meta = chat_web.metadata(web_plan, not_found=True)

        # Check the answer sentence by sentence (and apply strict mode).
        check_metadata: dict = {}
        grounding_score = None
        if _should_verify(final_status, style):
            check = check_tutor_answer(
                final_content, answer.chunks, question=asked, style=style,
                language=language, strict=session.strict_mode, client=service.client,
            )
            check_metadata = _check_metadata(check)
            if check.verification is not None:
                grounding_score = check.verification.get("score")
            if check.not_found:
                final_status = Message.AnswerStatus.NOT_FOUND
                final_content = service._build_not_found_message(language)
            else:
                final_content = check.content

        # Persist the answer, citations and session update in a second short
        # transaction.
        with transaction.atomic():
            assistant_message = Message.objects.create(
                session=session,
                role=Message.Role.ASSISTANT,
                content=final_content,
                answer_status=final_status,
                answer_style=style,
                language=language,
                top_similarity=answer.top_similarity,
                latency_ms=answer.latency_ms,
                model_used=answer.model,
                web_results=final_web_results,
                retrieval_trace=answer.retrieval_trace,
                prompt_version=answer.prompt_version,
                prompt_tokens=answer.prompt_tokens,
                response_tokens=answer.response_tokens,
                metadata={
                    **_message_metadata(answer.safety),
                    **_turn_metadata(answer.retrieval_query if (answer.retrieval_query or {}).get("text") or follow is None
                                     else follow.query_info(language), plan),
                    **check_metadata,
                    **web_meta,
                    **(follow.metadata() if follow is not None else {}),
                    **chat_reading.metadata(reading),
                },
                grounding_score=grounding_score,
            )

            self._store_citations(assistant_message, answer.chunks)

            session.title = session.title if session.title != "New chat" else self._make_title(question)
            session.save(update_fields=["title", "updated_at"])

        # Record audit events outside the transaction so a transient failure
        # recording them cannot roll back the persisted turn.
        small_talk = assistant_message.answer_status == Message.AnswerStatus.CONVERSATION
        if not small_talk:
            _record_hint(request.user, course, plan)
        if used_web_fallback:
            try:
                UsageEvent.objects.create(
                    user=request.user,
                    course=course,
                    event_type=UsageEvent.EventType.WEB_SEARCH,
                    description="Used the web-search fallback",
                )
            except Exception:  # noqa: BLE001
                logger.warning("Could not record web-search usage event", exc_info=True)

        try:
            if small_talk:
                # No model was asked: small talk is not one of the day's AI questions.
                raise _SkipUsage
            # Bills every model call of this request (query embedding,
            # answer, web summary) to the question.
            record_ai_usage(
                request.user,
                UsageEvent.EventType.CHAT_QUESTION,
                course=course,
                description=question[:200],
                metadata=_event_metadata(
                    assistant_message.answer_status, answer.top_similarity, answer.safety
                ),
                collector=current_collector(),
            )
        except _SkipUsage:
            pass
        except Exception:  # noqa: BLE001
            logger.warning("Could not record chat usage event", exc_info=True)

        return Response(
            {
                "question": MessageSerializer(user_message).data,
                "answer": MessageSerializer(assistant_message).data,
                "session_id": str(session.id),
                "not_found": assistant_message.answer_status
                == Message.AnswerStatus.NOT_FOUND,
                "web_search_available": assistant_message.answer_status
                == Message.AnswerStatus.NOT_FOUND and chat_web.available(web_plan),
                "retrieval_query": answer.retrieval_query or None,
            },
            status=status.HTTP_200_OK,
        )

    @action(detail=True, methods=["post"], throttle_classes=[ChatRateThrottle, AIRateLimitThrottle])
    def ask_stream(self, request, pk=None):
        """Stream the AI tutor's answer token-by-token over Server-Sent Events."""
        session = self.get_object()
        serializer = AskQuestionSerializer(data=request.data, context={"request": request})
        serializer.is_valid(raise_exception=True)

        data = serializer.validated_data
        question = data["question"]
        course = data["course"]

        if course.id != session.course_id:
            return Response(
                {
                    "error": {
                        "code": "course_mismatch",
                        "message": "That course does not match this chat session.",
                    }
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        raw_style = request.data.get("answer_style")
        raw_language = request.data.get("language")
        if raw_style is not None and raw_style not in _ANSWER_STYLES:
            return Response(
                {
                    "error": {
                        "code": "invalid_style",
                        "message": f"answer_style must be one of: {', '.join(_ANSWER_STYLES)}.",
                    }
                },
                status=status.HTTP_400_BAD_REQUEST,
            )
        if raw_language is not None and raw_language not in {"en", "bn", "auto"}:
            return Response(
                {
                    "error": {
                        "code": "invalid_language",
                        "message": "language must be one of: en, bn, auto.",
                    }
                },
                status=status.HTTP_400_BAD_REQUEST,
            )
        style = raw_style or session.answer_style
        # The question's language (Bangla/Banglish -> Bangla) unless the student chose one.
        language = answer_language(question, raw_language, session.language)

        # Read with the tutor: the document and page open in the reader (chat_reading.py).
        reading, refused = chat_reading.context_for(request.user, session, data)
        if refused is not None:
            return refused

        # "hi", "thanks", a crisis message, "?", "how do I upload a PDF?" (conversation.py): a template
        # reply - never diverted to videos or solving, never refused for the day's quota.
        talk = classify_intent(question).kind == SMALLTALK
        work = "" if talk else chat_code.work_kind(question)
        if work:
            # Pasted code, "Write BFS in Python", "differentiate x^3 + 2x": {"solving": {"code": true, "kind"}},
            # the model's answer, done - never the web (chat_code.py).
            return chat_code.answer_stream(self, request, session, course, question, language, style, work)
        if not talk and chat_videos.is_video_request(question):
            # Reply tokens, a {"videos": ...} event, then done - before any model call. In the reader:
            # the open page's topics ("videos for this page", "videos are wrong").
            return chat_videos.answer_stream(self, request, session, course, question, language, style,
                                             reading=reading)
        if not talk and chat_solve.is_solve_request(question):
            # "solve the questions of the attached PDF": {"solving"}, the worked answer, done - never the web.
            return chat_solve.answer_stream(self, request, session, course, question, language, style,
                                            reading=reading)

        # Checked here, before streaming starts, so the client gets a plain
        # 429 response rather than an error event mid-stream.
        if not talk:
            enforce_quota(request.user, QUESTION)

        # The response is streamed after this view (and the request's usage
        # middleware) returned, so the turn collects its own model calls.
        collector = UsageCollector()
        service = RAGService()
        # "explain it more simply", "and NADPH?": the question that stands on its own (chat_context.py).
        follow = None
        if not talk and is_follow_up(question) and not chat_reading.about_open_page(reading, question):
            with collector.activate():
                follow = chat_context.resolve(session, question, client=service.client)
        if follow is not None and follow.after_solution:
            # "explain the second step again": back to the paper and the worked solution.
            return chat_solve.answer_stream(self, request, session, course, question, language, style,
                                            follow_up=follow, reading=reading)
        asked = follow.standalone if follow is not None else question
        if not talk and chat_solve.reader_solves(reading, asked):
            # A question about a paper open in the reader ("what is the position vector of D?", "৩ নং
            # প্রশ্নের উত্তর কী?"): the model reads the open pages and works it out (chat_solve.py).
            return chat_solve.answer_stream(self, request, session, course, question, language, style,
                                            reading=reading, standalone=asked)

        with transaction.atomic():
            user_message = Message.objects.create(
                session=session,
                role=Message.Role.USER,
                content=question,
                language=language,
            )

        web_args = {"strict": session.strict_mode, "requested": data.get("web_search", False),
                    "allow": data.get("allow_web_search", False)}
        translated = ""
        try:
            first_plan = chat_web.plan(asked, **web_args)
            if first_plan.explicit:
                # "search the web and tell me ...": the material is not searched at all;
                # a Bangla request gets an English query as well.
                search = SearchResult()
                if not first_plan.question.isascii():
                    with collector.activate():
                        translated = chat_web.english_query(service, first_plan.question)
            else:
                with collector.activate():
                    search = service.search(
                        asked,
                        user_id=str(request.user.id),
                        course_id=str(course.id),
                        reading=reading,
                    )
        except AIEngineError as exc:
            user_message.delete()
            logger.exception("Tutor failed")
            return Response(
                {"error": {"code": "ai_error", "message": ai_error_message(exc)}},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )

        def _tokens(text: str):
            for part in re.findall(r"\S+\s*", text or ""):
                yield part
            if text and not re.search(r"\s$", text or ""):
                # ensure a trailing remainder with no whitespace is emitted
                pass

        def _sse(payload: dict) -> str:
            return f"data: {json.dumps(payload, cls=DjangoJSONEncoder, ensure_ascii=False)}\n\n"

        safety = safety_report(contains_injection(question), search.contexts)
        plan = _hint_plan(request.user, course, style, asked, search.understanding)
        web_plan = chat_web.plan(asked, search=search, translated=translated, **web_args)
        # "Searched your material for: ..." (a Bangla question's English query) or, for a
        # follow-up, "Understood as: ..." - shown before the first token and stored.
        query_info = search.query_info if search.retrieval_query or follow is None else follow.query_info(language)

        def _stream():
            accumulated: list[str] = []
            final_content = ""
            final_status = Message.AnswerStatus.GROUNDED
            final_web_results = []
            used_web_fallback = False
            chunks = search.chunks
            started = time.perf_counter()

            need_web = False
            web_meta: dict = {}
            cut_meta: dict = {}
            try:
                if (search.retrieval_query or follow is not None) and not web_plan.explicit:
                    # "Searched your material for: ..." / "Understood as: ..." before the first token.
                    yield _sse({"retrieval_query": query_info})
                if web_plan.explicit:
                    # "search the web and tell me ...": the web answers, not the material.
                    final_status = Message.AnswerStatus.NOT_FOUND
                    chunks = []
                    need_web = True
                elif search.intent == "smalltalk":
                    text = service.smalltalk_reply(
                        search, user_id=str(request.user.id), course_id=str(course.id), language=language,
                    )
                    final_status = Message.AnswerStatus.CONVERSATION
                    for token in _tokens(text):
                        accumulated.append(token)
                        yield _sse({"token": token, "delta": token})
                    final_content = text
                elif not search.is_confident or not search.chunks:
                    final_status = Message.AnswerStatus.NOT_FOUND
                    need_web = web_plan.searches
                    if not need_web:
                        text = chat_web.not_found_message(web_plan, language)
                        for token in _tokens(text):
                            accumulated.append(token)
                            yield _sse({"token": token, "delta": token})
                        final_content = text
                else:
                    from apps.ai_engine.prompts import (
                        build_tutor_prompt,
                        build_tutor_system_prompt,
                        new_nonce as _new_nonce,
                    )

                    nonce = _new_nonce()
                    system_prompt = build_tutor_system_prompt(style, language, nonce=nonce, hint_depth=plan)
                    prompt = build_tutor_prompt(
                        asked, search.contexts, NOT_FOUND_MARKER, nonce=nonce,
                        search_query=search.prompt_query, overview=search.overview_note, reading=search.reading,
                    )

                    # A stream that breaks off mid-answer (a busy model) starts again on the
                    # next model; one that breaks off again is said to be cut off.
                    streamed, broken = yield from stream_whole(
                        service.client,
                        lambda model: service.client.generate_stream(
                            prompt, system_instruction=system_prompt, temperature=0.0, max_output_tokens=4096,
                            model=model,
                        ),
                        _sse,
                    )
                    accumulated[:] = [streamed] if streamed else []

                    raw = streamed.strip()
                    if NOT_FOUND_MARKER in raw.upper() or (
                        not service.client.use_fallback and _looks_like_refusal(raw)
                    ):
                        final_status = Message.AnswerStatus.NOT_FOUND
                        final_content = chat_web.not_found_message(web_plan, language)
                        need_web = web_plan.searches
                        if need_web and accumulated:
                            # The web answer replaces the streamed refusal, not follows it.
                            accumulated.clear()
                            yield _sse({"reset": True})
                    else:
                        final_status = Message.AnswerStatus.GROUNDED
                        final_content = raw
                        if broken:
                            note = cut_off_note(language)
                            final_content = raw + note
                            cut_meta = {"cut": "busy"}
                            yield _sse({"token": note, "delta": note})

                if need_web:
                    outcome = yield from chat_web.stream(service, web_plan, language=language, sse=_sse)
                    web_meta = chat_web.metadata(web_plan, outcome)
                    if outcome.answered:
                        final_status = Message.AnswerStatus.WEB_SOURCE
                        final_content = outcome.content
                        final_web_results = outcome.results
                        chunks = []
                        used_web_fallback = True
                    else:
                        final_status = Message.AnswerStatus.NOT_FOUND
                        final_content = chat_web.not_found_message(web_plan, language, searched=True)
                        for token in _tokens(final_content):
                            yield _sse({"token": token, "delta": token})
                else:
                    web_meta = chat_web.metadata(web_plan, not_found=final_status == Message.AnswerStatus.NOT_FOUND)

                # Persist the answer.
                with transaction.atomic():
                    assistant_message = Message.objects.create(
                        session=session,
                        role=Message.Role.ASSISTANT,
                        content=final_content,
                        answer_status=final_status,
                        answer_style=style,
                        language=language,
                        top_similarity=search.top_similarity,
                        latency_ms=int((time.perf_counter() - started) * 1000),
                        model_used=service.client.active_model,
                        web_results=final_web_results,
                        retrieval_trace=_build_trace(search, started),
                        prompt_version=PROMPT_VERSION,
                        metadata={**_message_metadata(safety), **_turn_metadata(query_info, plan), **web_meta,
                                  **cut_meta, **(follow.metadata() if follow is not None else {}),
                                  **chat_reading.metadata(reading)},
                    )
                    self._store_citations(assistant_message, chunks)

                    session.title = session.title if session.title != "New chat" else self._make_title(question)
                    session.save(update_fields=["title", "updated_at"])

                if used_web_fallback:
                    try:
                        UsageEvent.objects.create(
                            user=request.user,
                            course=course,
                            event_type=UsageEvent.EventType.WEB_SEARCH,
                            description="Used the web-search fallback",
                        )
                    except Exception:  # noqa: BLE001
                        logger.warning("Could not record web-search usage event", exc_info=True)

                try:
                    if final_status != Message.AnswerStatus.CONVERSATION:
                        # Small talk asks no model, so it is not one of the day's AI questions.
                        record_ai_usage(
                            request.user,
                            UsageEvent.EventType.CHAT_QUESTION,
                            course=course,
                            description=question[:200],
                            metadata=_event_metadata(
                                assistant_message.answer_status, search.top_similarity, safety
                            ),
                            collector=collector,
                        )
                except Exception:  # noqa: BLE001
                    logger.warning("Could not record chat usage event", exc_info=True)

                # An answer cut off mid-way is labelled as such, not checked as a whole answer.
                verifying = _should_verify(final_status, style) and not cut_meta
                yield _sse(
                    {
                        "done": True,
                        "question": MessageSerializer(user_message).data,
                        "answer": MessageSerializer(assistant_message).data,
                        "session_id": str(session.id),
                        "not_found": assistant_message.answer_status
                        == Message.AnswerStatus.NOT_FOUND,
                        "web_search_available": assistant_message.answer_status
                        == Message.AnswerStatus.NOT_FOUND and chat_web.available(web_plan),
                        # A follow-up {"verification": ...} event comes next.
                        "verifying": verifying,
                        "retrieval_query": search.query_info if search.retrieval_query else None,
                    }
                )
                # After the answer, so it never delays the hint. Small talk
                # is no request for help with a concept.
                if final_status != Message.AnswerStatus.CONVERSATION:
                    _record_hint(request.user, course, plan)
            except Exception as exc:  # noqa: BLE001
                try:
                    user_message.delete()
                except Exception:  # noqa: BLE001
                    pass
                logger.exception("Tutor streaming failed")
                yield _sse({"error": {"code": "ai_error", "message": ai_error_message(exc)}})
                return

            if verifying:
                # After the answer is complete, so the check never delays it.
                yield _sse(self._verify_streamed(
                    assistant_message, final_content, chunks,
                    question=asked, style=style, language=language,
                    session=session, service=service, collector=collector, course=course,
                ))

        def stream():
            try:
                with collector.activate():
                    yield from _stream()
            finally:
                # A failed or abandoned turn still used the model; bill it.
                if collector.calls:
                    try:
                        record_unattributed_usage(
                            request.user, collector.claim(),
                            description="Unfinished tutor answer", course=course,
                        )
                    except Exception:  # noqa: BLE001
                        logger.warning("Could not record unfinished tutor usage", exc_info=True)

        response = StreamingHttpResponse(stream(), content_type="text/event-stream")
        response["Cache-Control"] = "no-cache"
        response["X-Accel-Buffering"] = "no"
        return response


    @action(detail=True, methods=["post"])
    def feedback(self, request, pk=None):
        """Record helpful / not-helpful feedback on an answer."""
        session = self.get_object()
        message_id = request.data.get("message")
        rating = request.data.get("rating")
        comment = (request.data.get("comment") or "")[:500]

        if not message_id:
            return Response(
                {
                    "error": {
                        "code": "missing_field",
                        "message": "A message id is required.",
                    }
                },
                status=status.HTTP_400_BAD_REQUEST,
            )
        if rating not in MessageFeedback.Rating.values:
            return Response(
                {
                    "error": {
                        "code": "invalid_rating",
                        "message": "Rating must be 'helpful' or 'not_helpful'.",
                    }
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            message = Message.objects.get(pk=message_id, session=session, role=Message.Role.ASSISTANT)
        except (Message.DoesNotExist, ValueError, TypeError):
            return Response(
                {
                    "error": {
                        "code": "not_found",
                        "message": "That message does not exist.",
                    }
                },
                status=status.HTTP_404_NOT_FOUND,
            )

        feedback, created = MessageFeedback.objects.get_or_create(
            message=message,
            defaults={
                "user": request.user,
                "rating": rating,
                "comment": comment,
            },
        )
        if not created:
            feedback.rating = rating
            feedback.comment = comment
            feedback.save(update_fields=["rating", "comment"])
        return Response(MessageFeedbackSerializer(feedback).data)

    @action(detail=True, methods=["get"], url_path="citation")
    def citation(self, request, pk=None):
        """Return the original passage behind a citation."""
        session = self.get_object()
        citation_id = request.query_params.get("citation")

        try:
            citation = Citation.objects.get(pk=citation_id, message__session=session)
        except (Citation.DoesNotExist, ValueError, TypeError):
            return Response(
                {
                    "error": {
                        "code": "not_found",
                        "message": "That citation does not exist.",
                    }
                },
                status=status.HTTP_404_NOT_FOUND,
            )

        # Return the full page text so the preview shows the real passage.
        from apps.documents.models import DocumentPage

        page = DocumentPage.objects.filter(
            document=citation.document, page_number=citation.page_number
        ).first()

        return Response(
            {
                "id": str(citation.id),
                "document_title": citation.document_title,
                "page_number": citation.page_number,
                "page_label": citation.page_label,
                "reference": citation.reference,
                "snippet": citation.snippet,
                "similarity": citation.similarity,
                "page_text": page.text if page else citation.snippet,
            }
        )

    @action(detail=False, methods=["post"], throttle_classes=[ChatRateThrottle])
    def web_search(self, request):
        """Run the optional web search and summarise the external sources."""
        serializer = WebSearchRequestSerializer(data=request.data, context={"request": request})
        serializer.is_valid(raise_exception=True)

        question = serializer.validated_data["question"]
        course = serializer.validated_data["course"]
        enforce_quota(request.user, QUESTION)

        try:
            results = search_web(question, max_results=5)
        except Exception:  # noqa: BLE001
            results = []
        if not results:
            return Response(
                {
                    "error": {
                        "code": "no_results",
                        "message": "The web search returned no results.",
                    }
                },
                status=status.HTTP_404_NOT_FOUND,
            )

        service = RAGService()
        try:
            answer = service.answer_with_web_sources(
                question,
                user_id=str(request.user.id),
                course_id=str(course.id),
                web_results=results,
            )
        except AIEngineError as exc:
            logger.warning("Web-sourced answer failed: %s", exc)
            return Response(
                {"error": {"code": "ai_error", "message": ai_error_message(exc)}},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )

        try:
            record_ai_usage(
                request.user,
                UsageEvent.EventType.WEB_SEARCH,
                course=course,
                description="Used the web-search fallback",
                collector=current_collector(),
            )
        except Exception:  # noqa: BLE001
            logger.warning("Could not record web-search usage event", exc_info=True)

        return Response(
            {
                "answer": answer.answer,
                "status": answer.status,
                "sources": results,
                "is_external": True,
            }
        )

    # -- helpers --------------------------------------------------------
    def _verify_streamed(
        self, message, content, chunks, *, question, style, language, session, service, collector, course,
    ) -> dict:
        """Check a streamed answer, store the result and return the follow-up event.

        Strict mode may rewrite the stored answer; the event carries the
        updated message so the client can swap it in.  The model calls of
        the check are billed to the cost quota, not as a second question.
        """
        try:
            check = check_tutor_answer(
                content, chunks, question=question, style=style, language=language,
                strict=session.strict_mode, client=service.client,
            )
            message.metadata = {**(message.metadata or {}), **_check_metadata(check)}
            fields = ["metadata"]
            if check.verification is not None:
                message.grounding_score = check.verification.get("score")
                fields.append("grounding_score")
            if check.not_found:
                message.content = service._build_not_found_message(language)
                message.answer_status = Message.AnswerStatus.NOT_FOUND
                fields += ["content", "answer_status"]
            elif check.content != content:
                message.content = check.content
                fields.append("content")
            message.save(update_fields=fields)
        except Exception:  # noqa: BLE001 - the answer was delivered; the check is extra
            logger.exception("Storing the tutor answer check failed")
            check = None
        try:
            record_unattributed_usage(
                session.user, collector.claim(), description="Tutor answer check", course=course,
            )
        except Exception:  # noqa: BLE001
            logger.warning("Could not record the answer check usage", exc_info=True)
        return {
            # Also "done": the last event of a stream always is.
            "done": True,
            "verification": check.verification if check else None,
            "strict": check.strict if check else None,
            "answer": MessageSerializer(message).data,
            "not_found": message.answer_status == Message.AnswerStatus.NOT_FOUND,
        }

    def _store_citations(self, message: Message, chunks) -> None:
        """Create the citation rows for an answer."""
        if not chunks:
            return

        from apps.documents.models import Chunk as ChunkModel

        # The chunks are looked up in one query.  Looking them up one by
        # one made an answer with five citations cost six queries, which
        # is the most frequent request the tutor handles.
        wanted: dict[tuple[str, int], object] = {}
        for chunk in chunks:
            try:
                index = int(chunk.metadata.get("chunk_index", 0) or 0)
            except (TypeError, ValueError):
                index = 0
            wanted[(str(chunk.document_id), index)] = chunk

        found: dict[tuple[str, int], object] = {}
        document_ids = {document_id for document_id, _ in wanted}
        if document_ids:
            for db_chunk in ChunkModel.objects.filter(document_id__in=list(document_ids)):
                key = (str(db_chunk.document_id), db_chunk.index)
                if key in wanted:
                    found[key] = db_chunk

        # Only persist citations for documents that still exist: a document
        # deleted between retrieval and persistence would otherwise violate
        # the non-null foreign key and roll back the whole turn.
        from apps.documents.models import Document

        candidate_document_ids = {
            str(chunk.document_id)
            for chunk in chunks
            if getattr(chunk, "document_id", None) is not None
        }
        surviving_document_ids: set[str] = set()
        if candidate_document_ids:
            surviving_document_ids = {
                str(pk)
                for pk in Document.objects.filter(
                    pk__in=list(candidate_document_ids)
                ).values_list("pk", flat=True)
            }

        citations = []
        for order, chunk in enumerate(chunks):
            if str(getattr(chunk, "document_id", "")) not in surviving_document_ids:
                continue
            try:
                index = int(chunk.metadata.get("chunk_index", 0) or 0)
            except (TypeError, ValueError):
                index = 0
            db_chunk = found.get((str(chunk.document_id), index))
            citations.append(
                Citation(
                    message=message,
                    chunk=db_chunk,
                    document_id=chunk.document_id,
                    document_title=chunk.document_title,
                    page_number=chunk.page_number,
                    page_label=chunk.page_label,
                    snippet=chunk.text[:1200],
                    similarity=chunk.similarity,
                    order=order,
                )
            )
        try:
            if citations:
                Citation.objects.bulk_create(citations)
        except Exception:  # noqa: BLE001
            logger.warning("Could not persist citations", exc_info=True)

    @staticmethod
    def _make_title(question: str) -> str:
        """Derive a short session title from the first question."""
        words = question.strip().split()
        if len(words) <= 6:
            return question.strip()[:200] or "New chat"
        return " ".join(words[:6])[:200]
