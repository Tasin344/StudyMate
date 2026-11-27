"""Web search for the tutor.

Used when the student asks the tutor to search the web, or when their course
material does not answer a question (apps/api/chat_web.py). Results are
external sources and the UI always labels them as such.

The ``ddgs`` library (no API key) scrapes the engines. Its default \"auto\"
choice picked engines that answered nothing from this machine (DuckDuckGo,
Brave, Mojeek), so the engines are named (``WEB_SEARCH_BACKENDS``): asked
together first, then one at a time (any one of them fails now and then: a
DNS error, nothing for a Bangla query), and through ``AI_HTTP_PROXY`` as the
last resort for a machine without direct internet. Results through Tor can be
for another query entirely, so results sharing no word with the query are
dropped. Found results are cached for ``WEB_SEARCH_CACHE_SECONDS``.
"""

from __future__ import annotations

import hashlib
import logging
import re
import time
from typing import Any
from urllib.parse import parse_qs, urlparse

from django.conf import settings
from django.core.cache import cache

logger = logging.getLogger("studymate.ai")

#: Result snippets are truncated to this length before being sent to the model.
MAX_SNIPPET_CHARS = 1200

#: Only http(s) links are surfaced to the student.
_ALLOWED_SCHEMES = {"http", "https"}

_BENGALI_RE = re.compile(r"[\u0980-\u09FF]")
_WORD_RE = re.compile(r"[\w\u0980-\u09FF]+")
#: Words that say nothing about what a result is about.
_STOPWORDS = frozenset(
    """about above after again also because been before being below between both could does doing during each from
    have having here into just more most much only other over right same should some such than that their them then
    there these they this those through under until very what when where which while whom whose will with would your
    tell please search find latest current today""".split()
)


def _clean_url(url: str) -> str | None:
    """Return a safe http(s) URL, or None if it is not usable."""
    if not url:
        return None
    try:
        parsed = urlparse(url)
    except ValueError:
        return None
    if parsed.scheme not in _ALLOWED_SCHEMES or not parsed.netloc:
        return None
    return url


def _unwrap_duckduckgo_url(url: str) -> str:
    """DuckDuckGo wraps results in a redirect; unwrap it when possible."""
    if "duckduckgo.com/l/" in url or "duckduckgo.com/duckduckgo.com/l/" in url:
        query = parse_qs(urlparse(url).query)
        target = query.get("uddg")
        if target:
            return target[0]
    return url


def _content_words(text: str) -> set[str]:
    return {w for w in _WORD_RE.findall((text or "").casefold()) if len(w) >= 4 and w not in _STOPWORDS}


def _normalise(raw_results, max_results: int) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    seen: set[str] = set()
    for item in raw_results or []:
        url = _unwrap_duckduckgo_url(item.get("href") or item.get("url") or "")
        safe_url = _clean_url(url)
        if not safe_url or safe_url in seen:
            continue
        seen.add(safe_url)
        snippet = re.sub(r"\s+", " ", item.get("body") or item.get("snippet") or "").strip()
        results.append(
            {
                "title": (item.get("title") or "Untitled result").strip()[:300],
                "url": safe_url,
                "snippet": snippet[:MAX_SNIPPET_CHARS],
                "source": "web",
            }
        )
        if len(results) >= max_results:
            break
    return results


def _relevant(query: str, results: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Drop results that share no word with the query.

    Only for queries with two or more content words: \"who is the pm of bd\"
    has none the results would repeat (\"Prime Minister of Bangladesh\").
    """
    words = _content_words(query)
    if len(words) < 2:
        return results
    return [r for r in results if words & _content_words(f"{r['title']} {r['snippet']} {r['url']}")]


#: Engines to use when none of the configured ones exists in the installed ddgs.
DEFAULT_BACKENDS = ("yahoo", "duckduckgo", "brave")
_warned_unknown: set[str] = set()


def _known_backends() -> set[str] | None:
    """The text engines the installed ddgs has (None when it cannot say).

    ddgs 9.16 dropped bing and google: a configured name it does not know is
    silently replaced by "auto", which took 7-10 s here (and sometimes failed
    on a DNS error) where yahoo answers in 1.5 s.
    """
    try:
        from ddgs.engines import ENGINES
    except Exception:  # noqa: BLE001 - an older/newer ddgs without the registry
        return None
    names = set((ENGINES or {}).get("text", {}) or {})
    return names or None


def _backends() -> list[str]:
    configured = getattr(settings, "WEB_SEARCH_BACKENDS", None) or list(DEFAULT_BACKENDS)
    if isinstance(configured, str):
        configured = configured.split(",")
    configured = [b.strip() for b in configured if b and b.strip()]
    known = _known_backends()
    if not known:
        return configured
    kept = [b for b in configured if b in known or b == "auto"]
    unknown = sorted(set(configured) - set(kept) - _warned_unknown)
    if unknown:
        _warned_unknown.update(unknown)
        logger.warning("Web search: the installed ddgs has no engine %s; using %s.", ", ".join(unknown),
                       ", ".join(kept or [b for b in DEFAULT_BACKENDS if b in known] or ["auto"]))
    return kept or [b for b in DEFAULT_BACKENDS if b in known] or ["auto"]


#: Before the first engine is asked again: yahoo, the engine that answers here, said "No results
#: found." to 40% of identical requests a second apart (measured 2026-11-24), the others to all.
RETRY_PAUSE_SECONDS = 0.8


def _attempts() -> list[tuple[str, str | None]]:
    """``(backend, proxy)`` pairs, in the order they are tried."""
    backends = _backends()
    together = ",".join(backends)
    attempts: list[tuple[str, str | None]] = [(together, None)]
    if len(backends) > 1:
        attempts += [(backend, None) for backend in backends]
    # The preferred engine once more (after RETRY_PAUSE_SECONDS), then Wikipedia's own search,
    # which finds a topic by its article title ("Calvin cycle") when the engines are flaky.
    attempts.append((backends[0], None))
    known = _known_backends() or set()
    if "wikipedia" in known and "wikipedia" not in backends:
        attempts.append(("wikipedia", None))
    proxy = (getattr(settings, "AI_HTTP_PROXY", "") or "").strip()
    if proxy and getattr(settings, "WEB_SEARCH_VIA_PROXY", True):
        attempts.append((together, proxy))
    return attempts


def search_web(query: str, max_results: int = 5) -> list[dict[str, Any]]:
    """Run a web search and return normalised results.

    Any failure yields an empty list: the web is a help for the tutor and must
    never break the chat.

    Returns:
        Up to ``max_results`` dicts with ``title``, ``url``, ``snippet`` and ``source``.
    """
    query = re.sub(r"\s+", " ", query or "").strip()[:300]
    if not query or not getattr(settings, "WEB_SEARCH_ENABLED", True):
        return []
    try:
        from ddgs import DDGS
    except ImportError:
        logger.warning("ddgs is not installed; web search is unavailable.")
        return []

    key = "websearch:v2:" + hashlib.sha256(f"{max_results}|{query.casefold()}".encode()).hexdigest()
    try:
        cached = cache.get(key)
    except Exception:  # noqa: BLE001 - a cache outage is no reason to fail
        cached = None
    if cached is not None:
        return cached

    region = "bd-bn" if _BENGALI_RE.search(query) else (getattr(settings, "WEB_SEARCH_REGION", "") or "wt-wt")
    timeout = int(getattr(settings, "WEB_SEARCH_TIMEOUT", 8) or 8)
    deadline = float(getattr(settings, "WEB_SEARCH_DEADLINE", 20.0) or 0)
    started = time.monotonic()
    failures: list[str] = []
    asked: set[tuple[str, str | None]] = set()
    for index, (backend, proxy) in enumerate(_attempts()):
        if index and deadline and time.monotonic() - started >= deadline:
            failures.append("deadline")
            break
        if (backend, proxy) in asked:
            time.sleep(RETRY_PAUSE_SECONDS)  # the same engine again: give it a moment
        asked.add((backend, proxy))
        # Wikipedia has no worldwide region ("wt" is not a language): English or Bangla.
        where = ("bd-bn" if region == "bd-bn" else "us-en") if backend == "wikipedia" else region
        try:
            with DDGS(proxy=proxy, timeout=timeout) as engine:
                raw = list(engine.text(query, max_results=max_results, backend=backend, region=where))
        except Exception as exc:  # noqa: BLE001 - the next engine may answer
            failures.append(f"{backend}{' (proxy)' if proxy else ''}: {str(exc)[:80]}")
            continue
        results = _relevant(query, _normalise(raw, max_results))
        if results:
            seconds = int(getattr(settings, "WEB_SEARCH_CACHE_SECONDS", 3600) or 0)
            if seconds > 0:  # 0 = no cache (None would mean \"forever\" to Django)
                try:
                    cache.set(key, results, seconds)
                except Exception:  # noqa: BLE001
                    pass
            return results
        failures.append(f"{backend}{' (proxy)' if proxy else ''}: nothing relevant")
    logger.warning("Web search for %r found nothing: %s", query[:80], "; ".join(failures))
    return []
