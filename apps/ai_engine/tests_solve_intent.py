"""Which messages ask the tutor to solve the questions of the uploaded paper.

A student uploaded a Bangla maths model question paper and wrote "solve the
questions of the attached PDF", then "solve all the question by your self and
teach me". Both were searched for in the material as if they were questions
about a topic (similarity 0.000), then on the web, where homework-helper sites
matched - nothing in the app knew a request about the whole paper.
"""

from django.test import SimpleTestCase

from apps.ai_engine.intents import SOLVE, classify_intent, refers_to_material, solve_request

SOLVE_REQUESTS = [
    "solve the questions of the attached PDF",
    "solve all the question by your self and teach me",
    "Solve all questions",
    "can you solve these questions?",
    "answer all the questions in the pdf",
    "solve question 3",
    "solve q3 and q4",
    "please solve the assignment",
    "solve this question paper",
    "do the exercises in chapter 2",
    "explain and solve the model test",
    "work out the problems in the worksheet",
    "teach me how to solve the questions in the pdf",
    "how do I solve the questions in this paper?",
    "solve the mcqs",
    "solve the creative questions one by one",
    "solve question no 5 from the paper",
    "solve the remaining questions",
    "solve the sums",
    "pdf er question gula solve kore dao",
    "prosno gulo solve koro",
    "sob proshner uttor dao",
    "question gulo solve kore bujhiye dao",
    "প্রশ্নগুলোর সমাধান করো",
    "সব প্রশ্নের উত্তর দাও",
    "৩ নং প্রশ্নের সমাধান করে দাও",
    "পিডিএফের প্রশ্নগুলো সমাধান করে বুঝিয়ে দাও",
    "do the first question",
    "solve 2(b)",
    "solve the 2nd question",
    "can u solve the pdf",
    "what is the answer to question 3?",
    "teach me the questions",
    "help me with the assignment",
    "solve this question",
    "go through the questions with me",
]

NOT_SOLVE = [
    "how do I solve quadratic equations?",
    "solve x^2 - 5x + 6 = 0",
    "solve the equation 2x + 3 = 7",
    "solve this question: what is the derivative of x squared?",
    "answer the question: what is photosynthesis",
    "can you solve problems with dynamic programming?",
    "what questions might come in the exam?",
    "what do these questions test?",
    "how many questions are in the pdf?",
    "give me practice questions on photosynthesis",
    "make questions from the pdf",
    "explain the light-dependent reactions",
    "summarize the pdf",
    "what is the halting problem?",
    "দ্বিঘাত সমীকরণ কিভাবে সমাধান করে?",
    "প্রশ্ন তৈরি করো",
    "recursion ki?",
    "answer my question about photosynthesis",
    "please answer my question",
    "answer this question",
    "can you answer the question i asked before?",
    "explain the paper by watson and crick",
    "explain the problem of evil",
    "solve the halting problem",
    "do you have the questions?",
    "answer the mcq about mitochondria",
]


class SolveRequestTests(SimpleTestCase):
    def test_requests_to_solve_the_papers_questions(self):
        missed = [text for text in SOLVE_REQUESTS if not solve_request(text)]
        self.assertEqual(missed, [])

    def test_questions_that_only_mention_solving_or_questions(self):
        wrong = [text for text in NOT_SOLVE if solve_request(text)]
        self.assertEqual(wrong, [])

    def test_the_intent_carries_the_words_that_may_name_the_document(self):
        intent = classify_intent("solve the questions of the math model test pdf")
        self.assertEqual(intent.kind, SOLVE)
        self.assertIn("math", intent.topic)
        self.assertNotIn("questions", intent.topic)
        self.assertEqual(classify_intent("solve all the question by your self and teach me").topic, [])


class RefersToMaterialTests(SimpleTestCase):
    """A message about the student's own file is never looked up on the web by itself."""

    def test_messages_about_the_uploaded_material(self):
        for text in ["what does the attached pdf say about vectors?", "explain the diagram in my notes",
                     "the uploaded file has a table on page 2, explain it", "এই পিডিএফে কী আছে?",
                     "pdf e ki lekha ache", "solve the questions of the attached PDF"]:
            with self.subTest(text=text):
                self.assertTrue(refers_to_material(text))

    def test_general_questions(self):
        for text in ["who is the prime minister of bangladesh?", "what is a pdf file format?",
                     "latest python release", "explain recursion"]:
            with self.subTest(text=text):
                self.assertFalse(refers_to_material(text))
