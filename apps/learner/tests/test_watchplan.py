"""The watch plan (apps/learner/watchplan.py): a few short videos for the concepts
that cost the student marks, a reason for each, the minute that explains the
concept, and a check quiz whose result updates mastery.

YouTube is faked: ``suggest_videos`` and the caption fetcher are patched.
"""

from __future__ import annotations

from datetime import timedelta
from unittest import mock

from django.test import TestCase, override_settings
from django.utils import timezone

from apps.learner import watchplan
from apps.learner.models import Concept, ConceptMastery, MasteryEvent, WatchItem, WatchPlan
from apps.learner.tests.factories import make_course, make_user
from apps.quizzes.models import Quiz, QuizAttempt


def video(vid, title, *, match=70, views=1000, published="2024-01-01T00:00:00Z", minutes=10):
    return {"id": vid, "title": title, "channel": "Channel", "duration_seconds": minutes * 60, "views": views,
            "published_at": published, "thumbnail": f"https://i.ytimg.com/vi/{vid}/mqdefault.jpg",
            "url": f"https://www.youtube.com/watch?v={vid}", "match": match, "why": [], "quote": "", "from": None}


def fake_suggest(catalogue):
    """``suggest_videos`` answering from ``{topic: [videos]}``; records the topics searched."""
    searched = []

    def suggest(user, course, *, q="", concept=None, language="auto", allow_api=True, shown=None):
        topic = concept.name if concept is not None else q
        searched.append(topic)
        videos = catalogue.get(topic, [])
        return {"query": f"{topic} computer science", "topic": topic, "language": "en",
                "source": "youtube" if videos else "search_link", "videos": videos[: shown or 4],
                "search_url": f"https://www.youtube.com/results?search_query={topic}"}

    return suggest, searched


class _PlanBase(TestCase):
    def setUp(self):
        self.user = make_user()
        self.course = make_course(self.user, code="CSE 483", title="Blockchain")
        self.concepts = {}
        for order, name in enumerate(["Blockchain", "Hash functions", "Digital signatures", "Proof of work",
                                      "Smart contract", "StudyMate AI"]):
            self.concepts[name] = Concept.objects.create(course=self.course, name=name, key=name.lower(), order=order,
                                                         importance=1.0 - order / 10)
        self.catalogue = {
            name: [video(f"{i:02d}aaaaaaaa"[:11], f"{name} explained", match=80),
                   video(f"{i:02d}bbbbbbbbb"[:11], f"{name} in 10 minutes", match=70),
                   video(f"{i:02d}ccccccccc"[:11], f"Intro to {name}", match=60)]
            for i, name in enumerate(self.concepts)
        }
        # Not a YouTube topic: the videos found are about other things.
        self.catalogue["StudyMate AI"] = [video("zzzzzzzzzzz", "Best AI study apps 2026", match=35)]
        patcher = mock.patch("apps.learner.watchplan._exam_risk", return_value={})
        self.exam_risk = patcher.start()
        self.addCleanup(patcher.stop)

    def miss(self, name, times=1, score=0.0):
        for i in range(times):
            MasteryEvent.objects.create(user=self.user, concept=self.concepts[name], course=self.course,
                                        source=MasteryEvent.Source.QUIZ, score=score,
                                        occurred_at=timezone.now() - timedelta(minutes=i))

    def mastery(self, name, p, evidence=3):
        ConceptMastery.objects.update_or_create(
            user=self.user, concept=self.concepts[name],
            defaults={"course": self.course, "probability": p, "evidence_count": evidence},
        )


class PickTopicsTests(_PlanBase):
    def test_misses_come_first_then_marks_at_risk_then_low_mastery(self):
        self.miss("Proof of work", 3)
        self.mastery("Proof of work", 0.25)
        self.mastery("Digital signatures", 0.3)
        self.mastery("Hash functions", 0.9)  # mastered: no video needed
        self.exam_risk.return_value = {self.concepts["Smart contract"].pk: 8.0}
        topics = watchplan.pick_topics(self.user, self.course, limit=3)
        self.assertEqual([t.concept.name for t in topics], ["Proof of work", "Smart contract", "Digital signatures"])
        self.assertEqual((topics[0].kind, topics[0].missed), ("missed", 3))
        self.assertEqual((topics[1].kind, topics[1].risk_marks), ("exam", 8.0))
        self.assertEqual(topics[2].kind, "weak")
        self.assertAlmostEqual(topics[2].mastery, 0.3)

    def test_mastered_concepts_are_left_out(self):
        for name in self.concepts:
            self.mastery(name, 0.95)
        self.assertEqual(watchplan.pick_topics(self.user, self.course, limit=4), [])

    def test_a_new_course_starts_with_its_foundations(self):
        topics = watchplan.pick_topics(self.user, self.course, limit=3)
        self.assertEqual([t.kind for t in topics], ["start"] * 3)
        self.assertEqual([t.concept.name for t in topics], ["Blockchain", "Hash functions", "Digital signatures"])

    def test_only_recent_misses_count(self):
        old = timezone.now() - timedelta(days=60)
        MasteryEvent.objects.create(user=self.user, concept=self.concepts["Smart contract"], course=self.course,
                                    source=MasteryEvent.Source.QUIZ, score=0.0, occurred_at=old)
        self.miss("Proof of work", 1)
        topics = watchplan.pick_topics(self.user, self.course, limit=1)
        self.assertEqual(topics[0].concept.name, "Proof of work")

    def test_another_students_misses_do_not_count(self):
        other = make_user("other")
        MasteryEvent.objects.create(user=other, concept=self.concepts["Smart contract"], course=self.course,
                                    source=MasteryEvent.Source.QUIZ, score=0.0)
        topics = watchplan.pick_topics(self.user, self.course, limit=1)
        self.assertEqual(topics[0].kind, "start")


class BuildPlanTests(_PlanBase):
    def build(self, **kwargs):
        suggest, searched = fake_suggest(self.catalogue)
        with mock.patch("apps.learner.watchplan.suggest_videos", side_effect=suggest):
            plan = watchplan.build_plan(self.user, self.course, **kwargs)
        return plan, searched

    @override_settings(WATCH_PLAN_SIZE=3)
    def test_a_plan_has_one_best_video_per_topic_and_two_alternatives(self):
        self.miss("Proof of work", 2)
        plan, _ = self.build()
        items = list(plan.items.order_by("position"))
        self.assertEqual(len(items), 3)
        first = items[0]
        self.assertEqual(first.topic, "Proof of work")
        self.assertEqual(first.reason["kind"], "missed")
        self.assertEqual(first.video["title"], "Proof of work explained")
        self.assertEqual([v["title"] for v in first.alternatives], ["Proof of work in 10 minutes", "Intro to Proof of work"])
        self.assertEqual(first.status, WatchItem.Status.TODO)
        self.assertIsNotNone(first.mastery_before)

    @override_settings(WATCH_PLAN_SIZE=6)
    def test_a_topic_youtube_does_not_cover_is_skipped(self):
        # "StudyMate AI" is the student's own project, not a YouTube topic.
        plan, searched = self.build()
        self.assertIn("StudyMate AI", searched)
        self.assertNotIn("StudyMate AI", [item.topic for item in plan.items.all()])
        self.assertEqual(plan.items.count(), 5)

    @override_settings(WATCH_PLAN_SIZE=6)
    def test_a_video_must_name_the_topic_unless_it_matches_the_notes_closely(self):
        # A vague concept ("Study materials" in a project report) found study-tips videos.
        self.catalogue["Blockchain"] = [video("aaaaaaaaaaa", "11 study tips for exams", match=55),
                                        video("bbbbbbbbbbb", "Blockchains in one lecture", match=50)]
        self.catalogue["Hash functions"] = [video("ccccccccccc", "SHA-256 step by step", match=75)]
        self.catalogue["Digital signatures"] = [video("ddddddddddd", "RSA explained", match=60)]
        plan, _ = self.build()
        videos = {item.topic: item.video for item in plan.items.all()}
        self.assertEqual(videos["Blockchain"]["title"], "Blockchains in one lecture")
        self.assertEqual(plan.items.get(topic="Blockchain").alternatives, [])
        self.assertEqual(videos["Hash functions"]["title"], "SHA-256 step by step", "a close match is kept")
        self.assertNotIn("Digital signatures", videos)

    @override_settings(WATCH_PLAN_SIZE=6)
    def test_short_videos_first_and_acronyms_need_a_close_match(self):
        self.catalogue["Blockchain"] = [video("aaaaaaaaaaa", "Blockchain: a 50 minute conference talk", match=85, minutes=50),
                                        video("bbbbbbbbbbb", "Blockchain explained", match=75, minutes=9)]
        self.concepts["AI"] = Concept.objects.create(course=self.course, name="AI", key="ai", order=0)
        self.catalogue["AI"] = [video("ccccccccccc", "Study Computer Science with AI at our university", match=46)]
        plan, _ = self.build()
        self.assertEqual(plan.items.get(topic="Blockchain").video["title"], "Blockchain explained")
        self.assertFalse(plan.items.filter(topic="AI").exists())

    def test_replacement_searches_run_together_too(self):
        for name in ["Blockchain", "Hash functions"]:
            self.catalogue[name] = [video("xxxxxxxxxxx", "Unrelated cooking video", match=10)]
        with override_settings(WATCH_PLAN_SIZE=2), mock.patch("apps.learner.watchplan.warm") as warm:
            plan, _ = self.build()
        self.assertEqual([call.args[1] for call in warm.call_args_list],
                         [["Blockchain", "Hash functions"], ["Digital signatures", "Proof of work"]])
        self.assertEqual(plan.items.count(), 2)

    @override_settings(WATCH_PLAN_SIZE=3)
    def test_a_video_is_not_repeated_when_another_one_teaches_the_topic(self):
        both = video("sssssssssss", "Blockchain and hash functions", match=90)
        self.catalogue["Blockchain"] = [both]
        self.catalogue["Hash functions"] = [both, video("ttttttttttt", "Hash functions explained", match=70)]
        self.catalogue["Digital signatures"] = [both]  # only that one: repeated (another minute of it)
        plan, _ = self.build()
        ids = [item.video["id"] for item in plan.items.order_by("position")]
        self.assertEqual(ids, ["sssssssssss", "ttttttttttt", "sssssssssss"])

    def test_the_first_searches_run_together(self):
        with override_settings(WATCH_PLAN_SIZE=3), mock.patch("apps.learner.watchplan.warm") as warm:
            self.build()
        warm.assert_called_once()
        self.assertEqual(warm.call_args.args[1], ["Blockchain", "Hash functions", "Digital signatures"])

    @override_settings(WATCH_PLAN_SIZE=2)
    def test_searches_are_bounded(self):
        for name in ["Blockchain", "Hash functions", "Digital signatures"]:
            self.catalogue[name] = [video("xxxxxxxxxxx", "Unrelated cooking video", match=10)]
        plan, searched = self.build()
        self.assertLessEqual(len(searched), 2 + 3)

    @override_settings(WATCH_PLAN_SIZE=2)
    def test_without_youtube_the_items_carry_a_search_link(self):
        self.catalogue = {}
        plan, _ = self.build()
        items = list(plan.items.order_by("position"))
        self.assertEqual(len(items), 2)
        self.assertIsNone(items[0].video)
        self.assertTrue(items[0].search_url.startswith("https://www.youtube.com/results?search_query="))

    @override_settings(WATCH_PLAN_SIZE=2)
    def test_rebuilding_replaces_the_plan(self):
        first, _ = self.build()
        second, _ = self.build()
        self.assertEqual(WatchPlan.objects.filter(user=self.user, course=self.course).count(), 1)
        self.assertEqual(first.pk, second.pk)
        self.assertEqual(second.items.count(), 2)

    @override_settings(WATCH_PLAN_SIZE=2)
    def test_rebuilding_keeps_the_progress_of_topics_still_in_the_plan(self):
        first, _ = self.build()
        item = first.items.get(topic="Blockchain")
        watchplan.mark_watched(item)
        item.moment = {"found": True, "start": 30, "end": 90, "quote": "a blockchain is"}
        item.mastery_before = 0.2
        item.save()
        second, _ = self.build()
        again = second.items.get(topic="Blockchain")
        self.assertEqual(again.status, WatchItem.Status.WATCHED)
        self.assertIsNotNone(again.watched_at)
        self.assertEqual(again.moment["start"], 30, "same video: the moment is kept")
        self.assertEqual(again.mastery_before, 0.2, "before = before the first video")
        # A different video for the topic: its own moment.
        self.catalogue["Blockchain"] = self.catalogue["Blockchain"][1:]
        third, _ = self.build()
        self.assertIsNone(third.items.get(topic="Blockchain").moment)
        self.assertEqual(third.items.get(topic="Blockchain").status, WatchItem.Status.WATCHED)

    @override_settings(WATCH_PLAN_SIZE=2)
    def test_nothing_to_fix_gives_an_empty_plan(self):
        for name in self.concepts:
            self.mastery(name, 0.95)
        plan, searched = self.build()
        self.assertEqual(plan.items.count(), 0)
        self.assertEqual(searched, [])


class ProgressTests(_PlanBase):
    def setUp(self):
        super().setUp()
        self.mastery("Proof of work", 0.3)
        self.miss("Proof of work", 2)
        suggest, _ = fake_suggest(self.catalogue)
        with override_settings(WATCH_PLAN_SIZE=2), mock.patch("apps.learner.watchplan.suggest_videos", side_effect=suggest):
            self.plan = watchplan.build_plan(self.user, self.course)
        self.item = self.plan.items.get(topic="Proof of work")

    def test_watched_then_checked_shows_the_score_and_mastery_before_and_now(self):
        watchplan.mark_watched(self.item)
        quiz = Quiz.objects.create(user=self.user, course=self.course, title="Repair: Proof of work")
        with mock.patch("apps.learner.watchplan.services.create_repair_session",
                        return_value={"quiz": quiz, "generated": 0, "flashcards": [], "due_cards": 0, "reader": None}) as repair:
            session = watchplan.start_check(self.user, self.item)
        self.assertEqual(repair.call_args.kwargs["questions"], 3)
        self.assertEqual(session["quiz"], quiz)
        QuizAttempt.objects.create(quiz=quiz, user=self.user, course=self.course, correct_count=2, question_count=3,
                                   percentage=66.7, score=2, total_points=3)
        self.mastery("Proof of work", 0.62)
        payload = watchplan.plan_payload(self.plan)
        entry = next(i for i in payload["items"] if i["topic"] == "Proof of work")
        self.assertEqual(entry["status"], "checked")
        self.assertEqual(entry["check"], {"correct": 2, "total": 3, "percentage": 66.7})
        self.assertAlmostEqual(entry["mastery_before"], 0.3)
        self.assertAlmostEqual(entry["mastery_now"], 0.62)
        self.assertEqual(payload["progress"], {"done": 1, "total": 2, "minutes": 20})

    def test_a_video_in_another_language_says_so(self):
        hindi = [{"start": 0.0, "end": 4.0, "text": "तो अब जो हमारा टॉपिक है वो है प्रूफ ऑफ वर्क"}]
        with mock.patch("apps.learner.watchplan.fetch_youtube_segments", return_value=hindi):
            self.assertEqual(watchplan.find_moment(self.item), {"found": False, "language": "hi"})

    def test_another_video_cycles_through_the_alternatives(self):
        titles = [self.item.video["title"]]
        for _ in range(3):
            watchplan.swap(self.item)
            titles.append(self.item.video["title"])
        self.assertEqual(titles, ["Proof of work explained", "Proof of work in 10 minutes", "Intro to Proof of work",
                                  "Proof of work explained"])
        self.assertIsNone(self.item.moment, "a new video has its own moment")

    def test_the_moment_is_found_once_and_kept(self):
        segments = [{"start": 0.0, "end": 60.0, "text": "welcome back to the channel, subscribe"},
                    {"start": 134.0, "end": 160.0, "text": "so what is proof of work? miners search for a nonce"},
                    {"start": 160.0, "end": 200.0, "text": "the block hash must be below the target, proof of work"}]
        with mock.patch("apps.learner.watchplan.fetch_youtube_segments", return_value=segments) as fetch:
            first = watchplan.find_moment(self.item)
            second = watchplan.find_moment(self.item)
        self.assertEqual(fetch.call_count, 1)
        self.assertEqual(first, second)
        self.assertEqual(first["start"], 134)
        entry = next(i for i in watchplan.plan_payload(self.plan)["items"] if i["id"] == self.item.pk)
        self.assertTrue(entry["watch_url"].endswith("&t=134s"), entry["watch_url"])


class MomentTests(TestCase):
    SEGMENTS = (
        [{"start": float(i * 5), "end": float(i * 5 + 5), "text": text} for i, text in enumerate([
            "hi everyone and welcome back", "today we talk about blockchains", "first a quick reminder",
            "please like and subscribe", "ok let's start"])]
        + [{"start": 130.0 + i * 6, "end": 136.0 + i * 6, "text": text} for i, text in enumerate([
            "so what is proof of work", "proof of work makes miners solve a puzzle",
            "the miner changes the nonce again and again", "until the block hash is below the target",
            "this costs a lot of energy which is why proof of work is secure",
            "anyone can verify the hash in one step"])]
        + [{"start": 420.0 + i * 6, "end": 426.0 + i * 6, "text": text} for i, text in enumerate([
            "now let's look at proof of stake", "validators lock up coins", "there is no mining at all"])]
    )
    NOTES = ["Proof of work requires miners to find a nonce so that the block hash is below the target."]

    def test_the_explanation_of_the_concept_is_found(self):
        moment = watchplan.moment_in(self.SEGMENTS, topic="Proof of work", notes=self.NOTES)
        self.assertEqual(moment["start"], 130)
        self.assertGreaterEqual(moment["end"], 160)
        self.assertLess(moment["end"], 420)
        self.assertIn("proof of work", moment["quote"].lower())

    def test_a_video_that_never_names_the_concept_has_no_moment(self):
        self.assertIsNone(watchplan.moment_in(self.SEGMENTS[:5], topic="Proof of work", notes=self.NOTES))
        self.assertIsNone(watchplan.moment_in([], topic="Proof of work", notes=self.NOTES))

    def test_a_moment_in_the_first_seconds_starts_at_zero(self):
        explanation = self.SEGMENTS[5:11]
        segments = [{"start": 0.0, "end": 3.0, "text": "hi"}] + [
            {"start": 3.0 + i * 6, "end": 9.0 + i * 6, "text": s["text"]} for i, s in enumerate(explanation)]
        self.assertEqual(watchplan.moment_in(segments, topic="Proof of work", notes=self.NOTES)["start"], 0)

    def test_the_concept_as_the_video_names_it(self):
        # "Embedding Generation" in the notes; the video says "embedding model".
        segments = [{"start": 0.0, "end": 8.0, "text": "welcome back"},
                    {"start": 40.0, "end": 48.0, "text": "an embedding model turns text into a vector"},
                    {"start": 48.0, "end": 56.0, "text": "similar meanings give similar vectors"}]
        moment = watchplan.moment_in(segments, topic="Embedding Generation", notes=["Embeddings are vectors."],
                                     title="What is an embedding model?")
        self.assertEqual(moment["start"], 40)
        self.assertIsNone(watchplan.moment_in(segments, topic="Embedding Generation", notes=[]))
        # The video does say the other word ("work"): the line must have all of them.
        stake = self.SEGMENTS[11:] + [{"start": 500.0, "end": 506.0, "text": "unlike proof of work there is no puzzle"}]
        moment = watchplan.moment_in(stake, topic="Proof of work", notes=[], title="Proof of stake explained")
        self.assertEqual(moment["start"], 500)

    def test_a_name_split_over_two_caption_lines(self):
        segments = [{"start": 0.0, "end": 5.0, "text": "welcome"},
                    {"start": 60.0, "end": 63.0, "text": "so what is proof of"},
                    {"start": 63.0, "end": 66.0, "text": "work? miners look for a nonce"},
                    {"start": 300.0, "end": 303.0, "text": "a proof"}, {"start": 330.0, "end": 333.0, "text": "of work"}]
        moment = watchplan.moment_in(segments, topic="Proof of work", notes=[])
        self.assertEqual((moment["start"], moment["end"]), (60, 66))

    def test_where_the_concept_is_introduced_rather_than_a_denser_part_later(self):
        intro = [{"start": 20.0, "end": 26.0, "text": "today: proof of work"},
                 {"start": 26.0, "end": 32.0, "text": "miners search for a nonce"},
                 {"start": 32.0, "end": 38.0, "text": "the block hash must be below the target"}]
        later = [{"start": 300.0 + 6 * i, "end": 306.0 + 6 * i, "text": "proof of work: the nonce, the block hash, the target"}
                 for i in range(3)]
        notes = ["Proof of work: miners find a nonce so that the block hash is below the target."]
        self.assertEqual(watchplan.moment_in(intro + later, topic="Proof of work", notes=notes)["start"], 20)
        # A passing mention early on does not win over the explanation.
        passing = [{"start": 20.0, "end": 26.0, "text": "later we will see proof of work"}]
        self.assertEqual(watchplan.moment_in(passing + later, topic="Proof of work", notes=notes)["start"], 300)

    def test_numbers_and_split_words(self):
        # "Photosystem II" is "photosystem 2" / "Photo system 2" in the captions.
        segments = [{"start": 0.0, "end": 6.0, "text": "welcome to this lesson on photosystems"},
                    {"start": 73.0, "end": 79.0, "text": "working in plants. photosystem 2 and"},
                    {"start": 79.0, "end": 85.0, "text": "photosystem 1 work together"},
                    {"start": 109.0, "end": 115.0, "text": "Photo system 2 has a sophisticated"},
                    {"start": 115.0, "end": 121.0, "text": "water splitting complex"}]
        moment = watchplan.moment_in(segments, topic="Photosystem II", notes=["Photosystem II splits water."])
        self.assertEqual(moment["start"], 73)
        self.assertEqual(watchplan.moment_in(segments[3:], topic="Photosystem two", notes=[])["start"], 109)

    def test_the_language_of_the_captions(self):
        hindi = [{"start": 0.0, "end": 4.0, "text": "तो अब जो हमारा टॉपिक है वो है फोटोलिसिस"},
                 {"start": 4.0, "end": 8.0, "text": "ऑफ वाटर। यहां तक हमने पढ़ा"}]
        self.assertEqual(watchplan.caption_language(hindi), "hi")
        self.assertEqual(watchplan.caption_language(self.SEGMENTS), "en")
        self.assertEqual(watchplan.caption_language([{"start": 0.0, "end": 4.0, "text": "ফটোলাইসিস মানে পানির বিভাজন"}]), "bn")
        self.assertEqual(watchplan.caption_language([{"start": 0.0, "end": 4.0, "text": "یہ ایک سبق ہے"}]), "ur")
        self.assertIsNone(watchplan.caption_language([]))

    def test_format(self):
        self.assertEqual(watchplan.clock(134), "2:14")
        self.assertEqual(watchplan.clock(3723), "1:02:03")
