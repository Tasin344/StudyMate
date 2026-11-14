"""Splitting past exam papers into questions with marks (``apps.learner.papers``)."""

from __future__ import annotations

from types import SimpleNamespace

from django.test import SimpleTestCase

from apps.learner import papers
from apps.learner.papers import PaperSegmentation, PaperQuestionOut, segment_paper, segment_text

# 1. A Bangladeshi university final: a header block, instructions, marks in the
#    right margin (a bare number at the end of the line after extraction).
DHAKA_FINAL = """University of Dhaka
Department of Botany
BIO 101: Photosynthesis
Final Examination 2023
Time: 3 hours Full marks: 70
[The figures in the right margin indicate full marks. Answer any five questions.]

1. (a) What is photosynthesis? Write its overall equation. 4
(b) Describe the structure of a chloroplast with a labelled diagram. 6
(c) Why are carotenoids called accessory pigments? 4
2. (a) Explain the Z-scheme of the light-dependent reactions. 8
(b) What is photolysis of water? 6
3. Describe the Calvin cycle and the role of RuBisCO in carbon fixation. 14
"""

# 2. "Q1" numbering, a) letters and [5] marks in brackets.
BRACKET_Q = """CSE 4111 Midterm 2022
Answer ALL questions.

Q1. a) Define information retrieval. [3]
b) What is an inverted index? Give an example. [5]
Q2. Explain TF-IDF weighting with an example. [7]
Q3 a) What is precision? [2]
b) What is recall? [2]
"""

# 3. "Question N" headings on their own line; "(10 marks)" written out.
QUESTION_HEADINGS = """Final exam - Spring 2024
Duration: 2 hours

Question 1
Explain how light intensity limits the rate of photosynthesis. (10 marks)

Question 2
Compare the light-dependent reactions with the Calvin cycle.
Use a table in your answer. (15 marks)
"""

# 4. A Bangla paper: Bangla digits, (ক)/(খ) letters, marks as Bangla numbers.
BANGLA = """জীববিজ্ঞান প্রথম পত্র
সময়: ৩ ঘণ্টা পূর্ণমান: ৫০
যেকোনো পাঁচটি প্রশ্নের উত্তর দাও।

১. (ক) সালোকসংশ্লেষণ কাকে বলে? ২
(খ) ক্লোরোফিলের গঠন বর্ণনা কর। ৮
২. ক্যালভিন চক্র ব্যাখ্যা কর। ১০
"""

# 5. Roman numerals under letters, "Marks: 5", sections and a running page footer.
ROMAN_SECTIONS = """BIO 101 Final 2021
Section A
Answer any two questions from this section.
1. (a) (i) Name the pigments of a chloroplast. [2]
(ii) Which wavelengths does chlorophyll absorb? [3]
(b) What is an action spectrum? Marks: 5
Page 1 of 2
2. Explain chemiosmosis in the thylakoid membrane. Marks: 10
Section B
3. (a) What is a limiting factor? [4]
(b) Explain the effect of temperature on photosynthesis. [6]
"""

# 6. Sub-questions on one line, "5 marks" written out and split marks.
INLINE = """Class test 2
1. (a) Define photolysis. [2] (b) Why do plants need water for photosynthesis? [3]
2. What is the role of NADPH in the Calvin cycle? 5 marks
3. Describe the structure of ATP synthase and how it makes ATP. (3+2)
"""

# 7. Short notes: group marks "2x5=10" shared by the parts.
SHORT_NOTES = """Final 2020
6. Write short notes on any two of the following: 2×5=10
a) Photosystem II
b) Electron transport chain
c) Stroma
"""

# 8. Marks only on the main question: shared evenly by its parts; a numbered
#    list inside a question is not a new question.
MAIN_ONLY = """Midterm 2022
4. Answer the following about the Calvin cycle: 12
(a) Name the three stages of the cycle.
(b) How many ATP are used per CO2 fixed?
(c) What is G3P used for?
5. Describe two experiments on limiting factors: 1. light 2. carbon dioxide. 8
"""


def numbers(segments):
    return [s.number for s in segments]


def marks(segments):
    return [s.marks for s in segments]


class HeuristicLayoutTests(SimpleTestCase):
    def test_dhaka_final_right_margin_marks(self):
        segments = segment_text(DHAKA_FINAL)
        self.assertEqual(numbers(segments), ["1(a)", "1(b)", "1(c)", "2(a)", "2(b)", "3"])
        self.assertEqual(marks(segments), [4, 6, 4, 8, 6, 14])
        self.assertEqual(segments[0].text, "What is photosynthesis? Write its overall equation.")
        joined = " ".join(s.text for s in segments)
        for header in ("University", "Time", "Full marks", "Answer any five", "right margin"):
            self.assertNotIn(header, joined)

    def test_q_numbering_and_bracket_marks(self):
        segments = segment_text(BRACKET_Q)
        self.assertEqual(numbers(segments), ["1(a)", "1(b)", "2", "3(a)", "3(b)"])
        self.assertEqual(marks(segments), [3, 5, 7, 2, 2])
        self.assertEqual(segments[2].text, "Explain TF-IDF weighting with an example.")

    def test_question_headings_and_written_marks(self):
        segments = segment_text(QUESTION_HEADINGS)
        self.assertEqual(numbers(segments), ["1", "2"])
        self.assertEqual(marks(segments), [10, 15])
        self.assertEqual(segments[1].text,
                         "Compare the light-dependent reactions with the Calvin cycle. Use a table in your answer.")
        self.assertNotIn("Duration", " ".join(s.text for s in segments))

    def test_bangla_digits_letters_and_marks(self):
        segments = segment_text(BANGLA)
        self.assertEqual(numbers(segments), ["1(ক)", "1(খ)", "2"])
        self.assertEqual(marks(segments), [2, 8, 10])
        self.assertEqual(segments[0].text, "সালোকসংশ্লেষণ কাকে বলে?")
        self.assertNotIn("সময়", " ".join(s.text for s in segments))

    def test_roman_sub_parts_sections_and_page_footer(self):
        segments = segment_text(ROMAN_SECTIONS)
        self.assertEqual(numbers(segments), ["1(a)(i)", "1(a)(ii)", "1(b)", "2", "3(a)", "3(b)"])
        self.assertEqual(marks(segments), [2, 3, 5, 10, 4, 6])
        joined = " ".join(s.text for s in segments)
        self.assertNotIn("Page 1", joined)
        self.assertNotIn("Section", joined)
        self.assertNotIn("Answer any two", joined)

    def test_inline_parts_written_and_split_marks(self):
        segments = segment_text(INLINE)
        self.assertEqual(numbers(segments), ["1(a)", "1(b)", "2", "3"])
        self.assertEqual(marks(segments), [2, 3, 5, 5])
        self.assertEqual(segments[1].text, "Why do plants need water for photosynthesis?")

    def test_group_marks_are_shared_by_the_parts(self):
        segments = segment_text(SHORT_NOTES)
        self.assertEqual(numbers(segments), ["6(a)", "6(b)", "6(c)"])
        self.assertEqual(marks(segments), [5, 5, 5])
        self.assertEqual(segments[0].context, "Write short notes on any two of the following:")

    def test_main_marks_shared_and_inner_lists_kept(self):
        segments = segment_text(MAIN_ONLY)
        self.assertEqual(numbers(segments), ["4(a)", "4(b)", "4(c)", "5"])
        self.assertEqual(marks(segments), [4, 4, 4, 8])
        self.assertIn("1. light 2. carbon dioxide", segments[3].text)
        self.assertEqual(segments[0].context, "Answer the following about the Calvin cycle:")

    def test_numbered_instructions_alternatives_and_restarted_sections(self):
        segments = segment_text(
            "Instructions:\n1. Answer any four questions.\n2. Figures in the right margin indicate full marks.\n"
            "Group A\n1. Define chlorophyll.\n5\n2. (a) Explain photolysis. [3]\nOR\n(a) Explain the Z-scheme. [3]\n"
            "(b) What is ATP? [2]\nGroup B\n1. What is a limiting factor? [5]\n"
            "2. Describe RuBisCO. 1.5 mg of enzyme is used. [5]\n"
        )
        self.assertEqual(numbers(segments), ["1", "2(a)", "2(a) (or)", "2(b)", "B1", "B2"])
        self.assertEqual(marks(segments), [5, 3, 3, 2, 5, 5])
        self.assertEqual(segments[-1].text, "Describe RuBisCO. 1.5 mg of enzyme is used.")

    def test_full_marks_from_the_header(self):
        self.assertEqual(papers.parse_full_marks(DHAKA_FINAL), 70)
        self.assertEqual(papers.parse_full_marks(BANGLA), 50)
        self.assertIsNone(papers.parse_full_marks(BRACKET_Q))

    def test_text_without_questions(self):
        self.assertEqual(segment_text("Lecture notes on photosynthesis.\nLight is energy."), [])
        self.assertEqual(segment_text(""), [])


class LlmSegmentationTests(SimpleTestCase):
    """The model's split is used only when it agrees with the heuristic and quotes the paper."""

    def fake(self, questions, *, fallback=False):
        output = PaperSegmentation(questions=[PaperQuestionOut(**q) for q in questions])
        return SimpleNamespace(generate_structured=lambda *a, **k: output, use_fallback=fallback,
                               active_model="gemini-test", last_model="gemini-test")

    def test_agreeing_model_split_is_used(self):
        client = self.fake([
            {"number": "1(a)", "text": "Define information retrieval.", "marks": 3},
            {"number": "1(b)", "text": "What is an inverted index? Give an example.", "marks": 5},
            {"number": "2", "text": "Explain TF-IDF weighting with an example.", "marks": 7},
            {"number": "3(a)", "text": "What is precision?", "marks": 2},
            {"number": "3(b)", "text": "What is recall?", "marks": 2},
        ])
        result = segment_paper(BRACKET_Q, client=client, use_llm=True)
        self.assertEqual(result.method, "llm")
        self.assertEqual(result.model_name, "gemini-test")
        self.assertEqual(marks(result.segments), [3, 5, 7, 2, 2])

    def test_invented_question_falls_back(self):
        client = self.fake([
            {"number": "1", "text": "Discuss the history of quantum chromodynamics in detail.", "marks": 3},
            {"number": "2", "text": "Explain TF-IDF weighting with an example.", "marks": 7},
            {"number": "3", "text": "What is precision?", "marks": 2},
            {"number": "4", "text": "What is recall?", "marks": 2},
            {"number": "5", "text": "What is an inverted index?", "marks": 5},
        ])
        result = segment_paper(BRACKET_Q, client=client, use_llm=True)
        self.assertEqual(result.method, "heuristic")
        self.assertEqual(numbers(result.segments), ["1(a)", "1(b)", "2", "3(a)", "3(b)"])

    def test_disagreeing_marks_fall_back(self):
        client = self.fake([
            {"number": "1(a)", "text": "Define information retrieval.", "marks": 30},
            {"number": "1(b)", "text": "What is an inverted index? Give an example.", "marks": 50},
            {"number": "2", "text": "Explain TF-IDF weighting with an example.", "marks": 70},
            {"number": "3(a)", "text": "What is precision?", "marks": 20},
            {"number": "3(b)", "text": "What is recall?", "marks": 20},
        ])
        self.assertEqual(segment_paper(BRACKET_Q, client=client, use_llm=True).method, "heuristic")

    def test_local_provider_is_never_trusted(self):
        client = self.fake([{"number": "1", "text": "Define information retrieval.", "marks": 3}], fallback=True)
        self.assertEqual(segment_paper(BRACKET_Q, client=client, use_llm=True).method, "heuristic")

    def test_model_error_falls_back(self):
        def boom(*args, **kwargs):
            raise RuntimeError("model down")

        client = SimpleNamespace(generate_structured=boom, use_fallback=False, active_model="m", last_model="m")
        self.assertEqual(segment_paper(DHAKA_FINAL, client=client, use_llm=True).method, "heuristic")

    def test_llm_off_uses_heuristic(self):
        result = segment_paper(DHAKA_FINAL, use_llm=False)
        self.assertEqual(result.method, "heuristic")
        self.assertEqual(len(result.segments), 6)
        self.assertEqual(papers.total_marks(result.segments), 42)
