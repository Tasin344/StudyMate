"""The tutor's answers from the web (both chat endpoints, apps/api/views_chat.py).

A question the course material does not answer used to get only "This answer
was not found in your uploaded material ... ask the AI tutor to run a web
search", also "who is the PM of Bangladesh right now?" and an explicit
"search the web and tell me ...", while nothing in the app could run one.
Now:

* an explicit request ("search the web ...", "google kore bolo ...",
  "ইন্টারনেটে খুঁজে বলো ...") is answered from a web search at once;
* a question the material does not answer is looked up on the web
  (``TUTOR_WEB_FALLBACK=auto``, the default);
* strict mode (and ``TUTOR_WEB_FALLBACK=ask``) keeps the tutor to the material
  and offers a "Search the web" button: the request's ``web_search`` flag;
* the answer is stored as ``web_source`` with its results, which the UI lists
  as sources under a "From the web, not your course material" label. The
  model is told to use only the results (its own knowledge is out of date
  for anything current) and today's date.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field

from django.conf import settings

from apps.ai_engine.intents import refers_to_material, web_search_query
from apps.ai_engine.web_search import search_web

from .streaming import cut_off_note, stream_whole

logger = logging.getLogger("studymate.ai")

AUTO, OFFER, OFF = "auto", "offer", "off"
#: Results searched for and shown per answer.
WEB_RESULTS = 5


@dataclass
class WebPlan:
    """What the web does for one tutor turn."""

    #: auto: search when the material has no answer; offer: show the button; off: nothing.
    mode: str = OFF
    #: Answer from the web now, without the material (asked for, or the button).
    explicit: bool = False
    #: Search queries, best first (an English one for a Bangla question first).
    queries: list[str] = field(default_factory=list)
    #: The question the web answer answers ("search the web and tell me X" -> X).
    question: str = ""
    #: The message is about the student's own file ("the attached pdf"): the web, which
    #: knows nothing of it, is only searched when asked for.
    about_material: bool = False

    @property
    def searches(self) -> bool:
        return self.mode == AUTO


@dataclass
class WebOutcome:
    query: str = ""
    results: list[dict] = field(default_factory=list)
    content: str = ""

    @property
    def answered(self) -> bool:
        return bool(self.results and self.content)


def plan(question: str, *, search=None, translated: str = "", strict: bool = False, requested: bool = False,
         allow: bool = False) -> WebPlan:
    """Decide what the web does for this question.

    ``search`` is the turn's retrieval result (its English query for a Bangla
    question) or ``translated`` (see :func:`with_english_query`); ``requested``
    is the "Search the web" button; ``allow`` (the
    API's older ``allow_web_search``) permits the fallback in strict mode.
    """
    fallback = (getattr(settings, "TUTOR_WEB_FALLBACK", AUTO) or AUTO).lower()
    if not getattr(settings, "WEB_SEARCH_ENABLED", True) or fallback == OFF:
        return WebPlan(question=question)
    asked = web_search_query(question)
    explicit = bool(asked) or bool(requested)
    about_material = not explicit and refers_to_material(question)
    if explicit or allow:
        mode = AUTO
    elif strict or fallback == "ask" or about_material:
        # "solve the questions of the attached PDF" was searched on the web and matched
        # homework-helper sites: a request about the student's file waits for the button.
        mode = OFFER
    else:
        mode = AUTO
    candidates = []
    if not translated and search is not None:
        translated = getattr(search, "retrieval_query", "") or ""
    translated = translated.strip()
    if translated:
        candidates.append(web_search_query(translated) or translated)
    candidates.append(asked or question)
    queries: list[str] = []
    for query in candidates:
        query = " ".join((query or "").split())[:300]
        if query and query.casefold() not in {q.casefold() for q in queries}:
            queries.append(query)
    return WebPlan(mode=mode, explicit=explicit, queries=queries, question=asked or question,
                   about_material=about_material and mode == OFFER)


def english_query(service, text: str) -> str:
    """The English search query for a Bangla/Banglish request ("" for English or on failure).

    An explicit request skips the material search, which is where a Bangla
    question is normally translated; Bangla results named the President less
    often than English ones. One quick model call (or the glossary fallback),
    as for any Bangla question.
    """
    try:
        understanding = service.understand(text)
    except Exception:  # noqa: BLE001 - the Bangla query still works
        logger.warning("Could not translate the web query", exc_info=True)
        return ""
    return (getattr(understanding, "translated", "") or "").strip()


def with_english_query(service, web_plan: WebPlan, **plan_args) -> WebPlan:
    """``web_plan`` with an English query first when the request is not in English."""
    if not web_plan.explicit or not web_plan.question or web_plan.question.isascii():
        return web_plan
    translated = english_query(service, web_plan.question)
    return plan(plan_args.pop("question"), translated=translated, **plan_args) if translated else web_plan


def find(web_plan: WebPlan) -> tuple[str, list[dict]]:
    """``(query, results)``: the first query that found something."""
    for query in web_plan.queries:
        results = search_web(query, max_results=WEB_RESULTS)
        if results:
            return query, results
    return (web_plan.queries[0] if web_plan.queries else ""), []


def stream(service, web_plan: WebPlan, *, language: str, sse):
    """Yield the SSE events of a web answer; return its :class:`WebOutcome`.

    ``{"web_search": {"query"}}`` first ("Searching the web for ..."), then
    the answer's tokens. A model failure propagates like any tutor failure.
    """
    yield sse({"web_search": {"query": web_plan.queries[0] if web_plan.queries else web_plan.question}})
    query, results = find(web_plan)
    if not results:
        return WebOutcome(query=query)
    prompt, system = service.web_answer_prompt(web_plan.question, results, language=language)
    text, broken = yield from stream_whole(
        service.client,
        lambda model: service.client.generate_stream(prompt, system_instruction=system, temperature=0.2,
                                                     max_output_tokens=2048, model=model),
        sse,
    )
    if broken:
        note = cut_off_note(language)
        text += note
        yield sse({"token": note, "delta": note})
    return WebOutcome(query=query, results=results, content=text.strip())


def answer(service, web_plan: WebPlan, *, language: str) -> WebOutcome:
    """The web answer without streaming (the ``ask`` endpoint)."""
    query, results = find(web_plan)
    if not results:
        return WebOutcome(query=query)
    prompt, system = service.web_answer_prompt(web_plan.question, results, language=language)
    text = service.client.generate(prompt, system_instruction=system, temperature=0.2, max_output_tokens=2048)
    return WebOutcome(query=query, results=results, content=(text or "").strip())


def metadata(web_plan: WebPlan, outcome: WebOutcome | None = None, *, not_found: bool = False) -> dict:
    """The ``web`` entry of the answer's metadata (``{}`` when the web played no part)."""
    if outcome is not None:
        return {"web": {"query": outcome.query, "found": bool(outcome.results)}}
    if not_found and web_plan.mode == OFFER:
        return {"web": {"offer": True}}
    return {}


def available(web_plan: WebPlan) -> bool:
    """Can the student ask for a web search (the ``web_search_available`` flag)?"""
    return web_plan.mode != OFF


def not_found_message(web_plan: WebPlan, language: str, *, searched: bool = False) -> str:
    """The reply when neither the material (nor, when searched, the web) has the answer."""
    if web_plan.about_material and not searched:
        if language == "bn":
            return ("আপনার আপলোড করা উপকরণে এটি খুঁজে পাইনি। বিষয়ের নাম, শিরোনাম বা পৃষ্ঠা নম্বর লিখে আবার "
                    "জিজ্ঞেস করুন। প্রশ্নপত্রের প্রশ্নগুলোর সমাধান চাইলে লিখুন “প্রশ্নগুলোর সমাধান করো”।")
        return ("I could not find that in your uploaded material for this course. Try naming the topic, a heading "
                "or the page number. To have the questions of a paper solved, write “solve the questions”.")
    if language == "bn":
        base = "আপনার আপলোড করা উপকরণে এই প্রশ্নের উত্তর পাওয়া যায়নি।"
        if searched:
            return (f"{base} এই মুহূর্তে ওয়েব সার্চেও কাজের কিছু পাওয়া যায়নি। "
                    "প্রশ্নটি অন্যভাবে লিখে দেখুন, অথবা সংশ্লিষ্ট ফাইলটি আপলোড করুন।")
        if web_plan.mode == OFFER:
            return (f"{base} কঠোর মোড টিউটরকে আপনার উপকরণের মধ্যেই রাখে; অনলাইনে খুঁজতে "
                    "“ওয়েবে খুঁজুন” চাপুন — ওয়েবের উত্তর বাইরের উৎস হিসেবে চিহ্নিত থাকবে।")
        if web_plan.mode == OFF:
            return f"{base} সংশ্লিষ্ট ফাইলটি আপলোড করলে এ বিষয়ে প্রশ্ন করতে পারবেন।"
        return f"{base} সংশ্লিষ্ট ফাইলটি আপলোড করুন, অথবা লিখুন “ওয়েবে খুঁজে বলো ...”।"
    base = "This answer was not found in your uploaded material for this course."
    if searched:
        return (f"{base} A web search found nothing useful just now either. "
                "Try rephrasing the question, or upload the relevant file.")
    if web_plan.mode == OFFER:
        return (f"{base} Strict mode keeps the tutor to your material; use “Search the web” to look it up "
                "online — web answers are marked as external sources.")
    if web_plan.mode == OFF:
        return f"{base} Upload the relevant file to ask about it."
    return f"{base} Upload the relevant file, or ask “search the web for …”."
