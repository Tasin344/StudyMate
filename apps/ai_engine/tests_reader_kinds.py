"""What a message sent from the reader asks for (apps/ai_engine/reading.py, intents.py).

The report: in the reader, "Summarise this page" -> "Videos on this" searched YouTube for
"Summarise this page Pattern recognition" (the question's words + the course title) while the
page was a Bangla maths paper; "videos are wrong" then went to the web and came back with tips
for fixing YouTube playback. Specific questions about the paper ("what is the position vector of
D?") found nothing in the Bangla text and went to the web as well.
"""

from django.test import SimpleTestCase

from apps.ai_engine.intents import VIDEOS, classify_intent, video_complaint
from apps.ai_engine.reading import looks_like_question_paper, names_a_question, page_request_topic


class VideoComplaintTests(SimpleTestCase):
    COMPLAINTS = [
        "videos are wrong",
        "you r suggesting wrong videos . vodeos should be about the topic of the current page . "
        "you r giving me videos based on course nam e",
        "these videos are not related",
        "The suggested videos are irrelevant",
        "wrong video",
        "the videos have nothing to do with this page",
        "video gula vul",
        "ভিডিওগুলো ভুল",
        "ভিডিওগুলো এই পেজের সাথে মিলছে না",
    ]
    NOT_COMPLAINTS = [
        "What is video compression?",
        "How does YouTube recommend videos?",
        "Which video codec is wrong for live streaming?",
        "the video lecture says chlorophyll is wrong, is it?",
        "How do I upload a video lecture?",
        "Explain this page",
    ]

    def test_complaints_about_the_suggested_videos(self):
        for text in self.COMPLAINTS:
            self.assertTrue(video_complaint(text), text)
            intent = classify_intent(text)
            self.assertEqual(intent.kind, VIDEOS, text)
            self.assertEqual(intent.topic, [], text)  # no topic of its own: the page's or the last question's

    def test_messages_that_only_mention_videos(self):
        for text in self.NOT_COMPLAINTS:
            self.assertFalse(video_complaint(text), text)


class PageRequestTopicTests(SimpleTestCase):
    def test_requests_about_the_page_name_no_topic_of_their_own(self):
        for text in ("Summarise this page.", "Explain this page.", "Key terms on this page",
                     "Quiz me on this page: ask me 2-3 short questions, one at a time.",
                     "suggest videos for this page", "ei page er video dao", "videos are wrong",
                     "এই পৃষ্ঠার জন্য ভিডিও সাজেস্ট করো", "Suggest videos for this page"):
            self.assertEqual(page_request_topic(text), "", text)

    def test_questions_with_a_topic_keep_it(self):
        self.assertIn("ribosomes", page_request_topic("What do ribosomes do?").lower())
        self.assertIn("domain", page_request_topic("How do I find the domain of f(x) = ln(5 - x)?"))
        self.assertIn("photosynthesis", page_request_topic("videos on photosynthesis for this page"))


class NamesAQuestionTests(SimpleTestCase):
    def test_references_to_a_question_of_the_paper(self):
        for text in ("What is the answer to question 3?", "solve question 2", "explain MCQ 4", "Q5 please",
                     "4 no proshner uttor ki?", "৩ নং প্রশ্নের উত্তর কী?", "explain creative question 1 part kha",
                     "2(b) bujhiye dao", "how to do number 7", "প্রশ্ন ৫ বুঝিয়ে দাও", "answer of 3(c)"):
            self.assertTrue(names_a_question(text), text)

    def test_other_numbers_are_no_question_of_the_paper(self):
        for text in ("What is a question paper?", "explain page 3", "What are the 3 laws of motion?",
                     "Who wrote chapter 2?", "What do ribosomes do?", "Explain this page", "x^2 - 5x + 6 = 0"):
            self.assertFalse(names_a_question(text), text)


class QuestionPaperTests(SimpleTestCase):
    BANGLA_PAGE = ("১. নিচের কোনটি চক্রক্রমিক কিন্তু প্রতিসম নয়?\n(ক) a² + b² + c²\n(খ) ab + bc + ca\n(গ) a²b + b²c + c²a\n"
                   "(ঘ) a³ + b³ + c³\n২. p(x) এর একটি উৎপাদক কোনটি?\n(ক) x + 1\n(খ) x − 1\n(গ) x + 2\n(ঘ) x − 6")
    ENGLISH_PAGE = ("1. Which expression is cyclic?\n(a) x + y (b) xy (c) x^2 (d) none\n"
                    "2. Find the domain of f(x) = ln(5 - x).\n3. Factorise x^3 - 6x^2 + 11x - 6. [4]")
    LECTURE = ("Ribosomes translate messenger RNA into proteins. Translation starts at the start codon and "
               "ends at a stop codon, while transfer RNA brings the amino acids.")

    def test_papers_by_title_or_by_their_page(self):
        self.assertTrue(looks_like_question_paper("Math_Model_Question_50marks.pdf", ""))
        self.assertTrue(looks_like_question_paper("Untitled scan", self.BANGLA_PAGE))
        self.assertTrue(looks_like_question_paper("Week 3", self.ENGLISH_PAGE))
        self.assertTrue(looks_like_question_paper("CSE 220 final exam 2023", ""))

    def test_lecture_material_is_no_paper(self):
        self.assertFalse(looks_like_question_paper("Cell organelles", self.LECTURE))
        self.assertFalse(looks_like_question_paper("Lecture 5 - Software testing", self.LECTURE))
        self.assertFalse(looks_like_question_paper("Midterm review notes", self.LECTURE))
