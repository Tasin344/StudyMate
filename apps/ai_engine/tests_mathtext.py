"""LaTeX from the page reader, written as plain text with Unicode symbols (apps/ai_engine/mathtext.py).

The cases live in mathtext_cases.json, which frontend/scripts/check-mathtext.mjs checks the SPA's
copy of the rules against (frontend/src/lib/mathText.js).
"""

import json
from pathlib import Path

from django.test import SimpleTestCase

from apps.ai_engine.mathtext import latex_to_text

CASES = json.loads((Path(__file__).parent / "mathtext_cases.json").read_text(encoding="utf-8"))


class LatexToTextTests(SimpleTestCase):
    def test_formulas_read_as_a_textbook_prints_them(self):
        for latex, expected in CASES["converted"]:
            with self.subTest(latex=latex):
                self.assertEqual(latex_to_text(latex), expected)

    def test_text_that_is_not_latex_is_left_alone(self):
        # Code in a CS course, file names, prices, Bangla prose.
        for text in CASES["unchanged"]:
            with self.subTest(text=text):
                self.assertEqual(latex_to_text(text), text)
