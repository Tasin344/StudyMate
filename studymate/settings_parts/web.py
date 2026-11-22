"""Settings for: the tutor's answers from the web.

A question the course material does not answer, or an explicit \"search the
web and tell me ...\", is answered from web search results, labelled in the UI
as external (apps/api/chat_web.py, apps/ai_engine/web_search.py). Strict mode
keeps the tutor to the material and offers a \"Search the web\" button instead.
"""

from __future__ import annotations

import os


def apply(ns: dict) -> None:
    env_bool = ns["env_bool"]
    env_int = ns["env_int"]
    env_float = ns["env_float"]
    running_tests = ns.get("_running_tests", lambda: False)()

    #: auto: a question the material does not answer is looked up on the web;
    #: ask: the tutor offers a "Search the web" button instead; off: never.
    mode = os.getenv("TUTOR_WEB_FALLBACK", "auto").strip().lower() or "auto"
    ns["TUTOR_WEB_FALLBACK"] = mode if mode in ("auto", "ask", "off") else "auto"
    #: Off in tests: no test may reach a search engine (tests switch it on and fake the engine).
    ns["WEB_SEARCH_ENABLED"] = False if running_tests else env_bool("WEB_SEARCH_ENABLED", True)
    #: Engines the ddgs library scrapes, asked together, then one at a time.
    backends = os.getenv("WEB_SEARCH_BACKENDS", "yahoo,duckduckgo,brave")
    ns["WEB_SEARCH_BACKENDS"] = [b.strip() for b in backends.split(",") if b.strip()] or ["yahoo", "duckduckgo", "brave"]
    #: ddgs region for non-Bangla queries (a Bangla query searches bd-bn).
    ns["WEB_SEARCH_REGION"] = os.getenv("WEB_SEARCH_REGION", "wt-wt").strip() or "wt-wt"
    #: Seconds per engine request, and for the whole search.
    ns["WEB_SEARCH_TIMEOUT"] = max(2, env_int("WEB_SEARCH_TIMEOUT", 8))
    ns["WEB_SEARCH_DEADLINE"] = max(0.0, env_float("WEB_SEARCH_DEADLINE", 20.0))
    #: Seconds a found result list is cached (0 = no cache).
    ns["WEB_SEARCH_CACHE_SECONDS"] = max(0, env_int("WEB_SEARCH_CACHE_SECONDS", 3600))
    #: Try AI_HTTP_PROXY (Tor) when the direct connection finds nothing.
    ns["WEB_SEARCH_VIA_PROXY"] = env_bool("WEB_SEARCH_VIA_PROXY", True)
