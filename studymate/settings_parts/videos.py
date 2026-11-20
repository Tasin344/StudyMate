"""Settings for: YouTube video suggestions (tutor chat and concepts).

The tutor suggests YouTube videos for a topic and ranks them against the
student's own notes (apps/learner/videos.py). It uses the YouTube Data API v3
with the project's key (free quota: 10,000 units a day; one search costs 100,
one ``videos.list`` 1), through ``AI_HTTP_PROXY`` when one is set. Without a
key, over quota or offline the student gets a "Search on YouTube" link instead.
See docs/superpowers/specs/2026-11-19-youtube-suggestions-design.md.
"""

from __future__ import annotations

import os


def apply(ns: dict) -> None:
    env_bool = ns["env_bool"]
    env_int = ns["env_int"]
    env_float = ns["env_float"]
    running_tests = ns.get("_running_tests", lambda: False)()

    #: YouTube Data API v3 key. Blank in tests: no test may reach YouTube.
    ns["YOUTUBE_API_KEY"] = "" if running_tests else os.getenv("YOUTUBE_API_KEY", "").strip()
    #: Off: no YouTube API calls at all, students get "Search on YouTube" links.
    ns["VIDEO_SUGGESTIONS_ENABLED"] = env_bool("VIDEO_SUGGESTIONS_ENABLED", True)
    #: Videos shown per suggestion list.
    ns["VIDEO_SUGGESTIONS_SHOWN"] = min(10, max(1, env_int("VIDEO_SUGGESTIONS_SHOWN", 4)))
    #: Candidates fetched per search (re-ranked against the notes; same quota cost).
    ns["YOUTUBE_SEARCH_RESULTS"] = min(50, max(5, env_int("YOUTUBE_SEARCH_RESULTS", 15)))
    #: Seconds a search result is cached per (query, language): 7 days.
    ns["YOUTUBE_CACHE_SECONDS"] = max(60, env_int("YOUTUBE_CACHE_SECONDS", 7 * 24 * 3600))
    #: Shorter videos (Shorts) and longer ones (streams) are dropped.
    ns["VIDEO_MIN_SECONDS"] = max(0, env_int("VIDEO_MIN_SECONDS", 120))
    ns["VIDEO_MAX_SECONDS"] = max(ns["VIDEO_MIN_SECONDS"] + 60, env_int("VIDEO_MAX_SECONDS", 2 * 3600))
    #: Country the videos must be watchable in (ISO 3166-1 alpha-2, blank = any).
    ns["YOUTUBE_REGION_CODE"] = os.getenv("YOUTUBE_REGION_CODE", "BD").strip().upper()
    #: Seconds per HTTP request, and for the whole lookup including new proxy circuits.
    ns["YOUTUBE_TIMEOUT"] = max(2.0, env_float("YOUTUBE_TIMEOUT", 12.0))
    ns["YOUTUBE_DEADLINE"] = max(5.0, env_float("YOUTUBE_DEADLINE", 30.0))
    #: New Tor circuits tried when an exit node is blocked or cuts the response off.
    ns["YOUTUBE_MAX_ROTATIONS"] = max(0, env_int("YOUTUBE_MAX_ROTATIONS", 6))
    #: Video suggestion requests per user and hour (GET /api/learner/videos/).
    ns["REST_FRAMEWORK"]["DEFAULT_THROTTLE_RATES"]["video_suggestions"] = (
        f"{max(1, env_int('RATE_LIMIT_VIDEOS', 60))}/hour"
    )

    # Watch plan (apps/learner/watchplan.py): a few videos for what costs the student marks.
    #: Videos in a plan.
    ns["WATCH_PLAN_SIZE"] = min(8, max(1, env_int("WATCH_PLAN_SIZE", 4)))
    #: Extra topics searched when a topic's videos are about something else (bounds the quota a plan uses).
    ns["WATCH_PLAN_EXTRA_SEARCHES"] = min(6, max(0, env_int("WATCH_PLAN_EXTRA_SEARCHES", 3)))
    #: A topic whose best video matches the notes below this (0-100) is not a YouTube topic and is skipped.
    ns["WATCH_PLAN_MIN_MATCH"] = min(100, max(0, env_int("WATCH_PLAN_MIN_MATCH", 40)))
    #: Wrong answers count as "missed" for this many days.
    ns["WATCH_PLAN_MISS_DAYS"] = max(1, env_int("WATCH_PLAN_MISS_DAYS", 30))
    #: Plans built per user and hour (each build can search YouTube WATCH_PLAN_SIZE + EXTRA times).
    ns["REST_FRAMEWORK"]["DEFAULT_THROTTLE_RATES"]["watch_plan"] = (
        f"{max(1, env_int('RATE_LIMIT_WATCH_PLAN', 10))}/hour"
    )
    #: Watch-plan item actions per user and hour (finding the moment reads the video's captions).
    ns["REST_FRAMEWORK"]["DEFAULT_THROTTLE_RATES"]["watch_item"] = (
        f"{max(1, env_int('RATE_LIMIT_WATCH_ITEM', 120))}/hour"
    )
