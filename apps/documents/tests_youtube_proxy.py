"""The YouTube transcript import goes through AI_HTTP_PROXY with Tor circuit rotation.

On this machine the only way out is Tor; YouTube often refuses an exit node
with an HTML 403 page, a bot check or a dropped connection. Every request of
the import carries the proxy, and a blocked exit gets a new circuit (new SOCKS
credentials), bounded by YOUTUBE_MAX_ROTATIONS. ``requests`` is mocked.
"""

from __future__ import annotations

import json
from unittest import mock

import requests
from django.test import SimpleTestCase, override_settings

from apps.documents import youtube

VIDEO_ID = "dQw4w9WgXcQ"
WATCH = (
    '<html><script>var ytInitialPlayerResponse = {"captions": {"playerCaptionsTracklistRenderer": '
    '{"captionTracks": [{"baseUrl": "https://www.youtube.com/api/timedtext?v=dQw4w9WgXcQ&lang=en", '
    '"languageCode": "en"}]}}};</script></html>'
)
CAPTIONS = '<transcript><text start="0">Chlorophyll absorbs light.</text><text start="2">It is green.</text></transcript>'


class Resp:
    def __init__(self, text, status=200, content_type="text/html; charset=utf-8"):
        self.text = text
        self.status_code = status
        self.headers = {"Content-Type": content_type}
        self.content = text.encode("utf-8")

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.exceptions.HTTPError(f"{self.status_code} error")

    def json(self):
        return json.loads(self.text)


BLOCKED = Resp("<!DOCTYPE html><html><title>Error 403 (Forbidden)!!1</title></html>", status=403)
BOT_CHECK = Resp('<html>Sign in to confirm you\u2019re not a bot</html>')


def fake_get(sequence):
    """``requests.get`` that answers the watch page, then the caption track, after the given failures."""
    calls = []
    failures = list(sequence)

    def get(url, **kwargs):
        calls.append({"url": url, **kwargs})
        if failures:
            failure = failures.pop(0)
            if isinstance(failure, BaseException):
                raise failure
            return failure
        if "/watch" in url:
            return Resp(WATCH)
        if "timedtext" in url:
            return Resp(CAPTIONS, content_type="text/xml")
        return Resp("", status=404)

    return mock.Mock(side_effect=get), calls


@override_settings(YOUTUBE_MAX_ROTATIONS=3, YOUTUBE_DEADLINE=30.0)
class TranscriptProxyTests(SimpleTestCase):
    def fetch(self, get):
        with mock.patch("apps.documents.youtube.requests.get", get):
            return youtube.fetch_youtube_transcript(f"https://www.youtube.com/watch?v={VIDEO_ID}")

    @override_settings(AI_HTTP_PROXY="")
    def test_without_a_proxy_nothing_changes(self):
        get, calls = fake_get([])
        self.assertIn("Chlorophyll absorbs light.", self.fetch(get))
        self.assertTrue(calls)
        self.assertTrue(all(not call.get("proxies") for call in calls), calls)

    @override_settings(AI_HTTP_PROXY="socks5h://127.0.0.1:9050")
    def test_every_request_goes_through_the_proxy(self):
        get, calls = fake_get([])
        self.fetch(get)
        for call in calls:
            self.assertTrue(call["proxies"]["https"].startswith("socks5h://"), call)
            self.assertTrue(call["proxies"]["https"].endswith("127.0.0.1:9050"), call)

    @override_settings(AI_HTTP_PROXY="socks5h://127.0.0.1:9050")
    def test_a_blocked_exit_gets_a_new_circuit(self):
        get, calls = fake_get([BLOCKED, requests.exceptions.ConnectionError("SOCKS5 failure"), BOT_CHECK])
        self.assertIn("Chlorophyll absorbs light.", self.fetch(get))
        watch_proxies = [c["proxies"]["https"] for c in calls if "/watch" in c["url"]]
        self.assertEqual(len(watch_proxies), 4)
        self.assertEqual(len(set(watch_proxies)), 4, watch_proxies)

    @override_settings(AI_HTTP_PROXY="socks5h://127.0.0.1:9050")
    def test_rotations_are_bounded(self):
        get, calls = fake_get([BLOCKED] * 50)
        with self.assertRaises(ValueError):
            self.fetch(get)
        # 3 new circuits for the whole import, not per request.
        self.assertLessEqual(len(calls), 3 + 1 + 3 + 1)

    @override_settings(AI_HTTP_PROXY="")
    def test_without_a_proxy_a_block_is_not_retried(self):
        get, calls = fake_get([BLOCKED] * 10)
        with self.assertRaises(ValueError):
            self.fetch(get)
        self.assertEqual(len([c for c in calls if "/watch" in c["url"]]), 1)


@override_settings(YOUTUBE_MAX_ROTATIONS=3, YOUTUBE_DEADLINE=30.0)
class TranscriptFailureMessageTests(SimpleTestCase):
    """A student was told "No transcript could be fetched for this YouTube video."
    when Tor exits were refused; the retry a minute later imported it. Out of
    reach and "this video has no captions" are different things to say."""

    def fetch(self, get):
        with mock.patch("apps.documents.youtube.requests.get", get):
            return youtube.fetch_youtube_transcript(f"https://www.youtube.com/watch?v={VIDEO_ID}")

    @override_settings(AI_HTTP_PROXY="socks5h://127.0.0.1:9050")
    def test_youtube_out_of_reach_says_try_again(self):
        get, _ = fake_get([BLOCKED] * 50)
        with self.assertRaises(youtube.TranscriptUnavailable) as caught:
            self.fetch(get)
        self.assertEqual(caught.exception.code, "youtube_unreachable")
        self.assertIn("try again", str(caught.exception).lower())

    @override_settings(AI_HTTP_PROXY="socks5h://127.0.0.1:9050")
    def test_a_bot_check_on_every_exit_is_out_of_reach_too(self):
        get, _ = fake_get([BOT_CHECK] * 50)
        with self.assertRaises(youtube.TranscriptUnavailable) as caught:
            self.fetch(get)
        self.assertEqual(caught.exception.code, "youtube_unreachable")

    @override_settings(AI_HTTP_PROXY="")
    def test_a_video_without_captions_says_so(self):
        def get(url, **kwargs):
            if "/watch" in url:
                return Resp("<html><title>A video</title><body>no caption tracks here</body></html>")
            return Resp("", status=200, content_type="text/xml")

        with self.assertRaises(youtube.TranscriptUnavailable) as caught:
            self.fetch(mock.Mock(side_effect=get))
        self.assertEqual(caught.exception.code, "no_captions")
        self.assertIn("no captions", str(caught.exception).lower())

    @override_settings(AI_HTTP_PROXY="")
    def test_listed_captions_that_could_not_be_fetched_are_out_of_reach(self):
        # The watch page lists caption tracks (the video has captions), but the track
        # answers empty and the other routes fail: "try again", not "no captions".
        def get(url, **kwargs):
            if "/watch" in url:
                return Resp(WATCH)
            return Resp("", status=200, content_type="text/xml")

        with self.assertRaises(youtube.TranscriptUnavailable) as caught:
            self.fetch(mock.Mock(side_effect=get))
        self.assertEqual(caught.exception.code, "youtube_unreachable")


@override_settings(YOUTUBE_MAX_ROTATIONS=3, YOUTUBE_DEADLINE=30.0, AI_HTTP_PROXY="")
class CaptionSegmentTests(SimpleTestCase):
    """Timed caption lines, for "Watch 2:14-6:40" in the watch plan."""

    def fetch(self, get):
        with mock.patch("apps.documents.youtube.requests.get", get):
            return youtube.fetch_youtube_segments(VIDEO_ID)

    def test_the_caption_track_gives_timed_lines(self):
        get, _ = fake_get([])
        segments = self.fetch(get)
        self.assertEqual([(s["start"], s["text"]) for s in segments],
                         [(0.0, "Chlorophyll absorbs light."), (2.0, "It is green.")])
        self.assertEqual(segments[0]["end"], 2.0)  # until the next line
        self.assertGreater(segments[1]["end"], segments[1]["start"])

    def test_the_other_caption_formats(self):
        srv3 = Resp('<timedtext format="3"><body><p t="1500" d="2000">Hello &amp; welcome</p>'
                    '<p t="4000" d="1000">Bye</p></body></timedtext>', content_type="text/xml")
        self.assertEqual(youtube.parse_segments(srv3),
                         [{"start": 1.5, "end": 3.5, "text": "Hello & welcome"}, {"start": 4.0, "end": 5.0, "text": "Bye"}])
        json3 = Resp(json.dumps({"events": [{"tStartMs": 1000, "dDurationMs": 2000, "segs": [{"utf8": "Hi "}, {"utf8": "there"}]},
                                            {"tStartMs": 3000, "segs": [{"utf8": "\n"}]}]}),
                     content_type="application/json")
        self.assertEqual(youtube.parse_segments(json3), [{"start": 1.0, "end": 3.0, "text": "Hi there"}])

    def test_a_refusal_page_is_out_of_reach(self):
        get, _ = fake_get([BLOCKED] * 20)
        with self.assertRaises(youtube.TranscriptUnavailable) as caught:
            self.fetch(get)
        self.assertEqual(caught.exception.code, "youtube_unreachable")
