"""Tests for the suffix stemmer.

The stemmer decides whether a question and a passage are talking about the
same thing, so a wrong stemmer quietly destroys the lexical half of the
retriever.  The expectations below are the classic Porter test vocabulary:
they are the words the algorithm was written against, so a change that
breaks them has broken the algorithm rather than improved it.
"""

from __future__ import annotations

from django.test import SimpleTestCase

from apps.ai_engine.stemmer import stem

#: (word, expected stem) pairs from the Porter test vocabulary.
PORTER_VOCABULARY = [
    ("caresses", "caress"),
    ("ponies", "poni"),
    ("ties", "ti"),
    ("caress", "caress"),
    ("cats", "cat"),
    ("feed", "feed"),
    ("agreed", "agre"),
    ("disabled", "disabl"),
    ("matting", "mat"),
    ("mating", "mate"),
    ("meeting", "meet"),
    ("milling", "mill"),
    ("meeting", "meet"),
    ("hopping", "hop"),
    ("tanned", "tan"),
    ("falling", "fall"),
    ("hissing", "hiss"),
    ("fizzed", "fizz"),
    ("failing", "fail"),
    ("filing", "file"),
    ("happy", "happi"),
    ("sky", "sky"),
    ("relational", "relat"),
    ("conditional", "condit"),
    ("rational", "ration"),
    ("valenci", "valenc"),
    ("hesitanci", "hesit"),
    ("digitizer", "digit"),
    ("conformabli", "conform"),
    ("radicalli", "radic"),
    ("differentli", "differ"),
    ("vileli", "vile"),
    ("analogousli", "analog"),
    ("vietnamization", "vietnam"),
    ("predication", "predic"),
    ("operator", "oper"),
    ("feudalism", "feudal"),
    ("decisiveness", "decis"),
    ("hopefulness", "hope"),
    ("callousness", "callous"),
    ("formality", "formal"),
    ("sensitivity", "sensit"),
    ("triplicate", "triplic"),
    ("formative", "form"),
    ("formalize", "formal"),
    ("electricity", "electr"),
    ("electrical", "electr"),
    ("hopeful", "hope"),
    ("goodness", "good"),
    ("revival", "reviv"),
    ("allowance", "allow"),
    ("inference", "infer"),
    ("airliner", "airlin"),
    ("gyroscopic", "gyroscop"),
    ("adjustable", "adjust"),
    ("defensible", "defens"),
    ("irritant", "irrit"),
    ("replacement", "replac"),
    ("adjustment", "adjust"),
    ("dependent", "depend"),
    ("adoption", "adopt"),
    ("communism", "commun"),
    ("activate", "activ"),
    ("angularity", "angular"),
    ("homologous", "homolog"),
    ("effective", "effect"),
    ("bowdlerize", "bowdler"),
    ("probate", "probat"),
    ("rate", "rate"),
    ("cease", "ceas"),
    ("controll", "control"),
    ("roll", "roll"),
]


class StemmerTests(SimpleTestCase):
    """The stemmer against the vocabulary it was written for."""

    def test_the_porter_vocabulary(self):
        failures = [
            f"{word} -> {stem(word)} (expected {expected})"
            for word, expected in PORTER_VOCABULARY
            if stem(word) != expected
        ]
        self.assertEqual(failures, [], "\n".join(failures))

    def test_a_short_word_is_left_alone(self):
        for word in ("as", "is", "in", "it", "of"):
            self.assertEqual(stem(word), word)

    def test_a_non_english_word_is_left_alone(self):
        """Bengali is not inflected the way English is."""
        self.assertEqual(stem("রিট্রিভাল"), "রিট্রিভাল")

    def test_a_number_is_left_alone(self):
        self.assertEqual(stem("2024"), "2024")

    def test_the_stem_is_idempotent_for_our_purposes(self):
        """Stemming a stem must not keep cutting it away.

        The lexical index compares stems, so a stem that changes when it is
        stemmed again would make two different words compare equal in one
        direction only, which is worse than no stemming at all.
        """
        for word, _expected in PORTER_VOCABULARY:
            once = stem(word)
            self.assertEqual(
                stem(once),
                once,
                f"stemming {word!r} twice gave {stem(once)!r}, not {once!r}",
            )

    def test_the_forms_of_one_word_meet(self):
        """The point of the stemmer: inflections share a stem."""
        forms = ["store", "stores", "stored", "storing"]
        stems = {stem(form) for form in forms}
        self.assertEqual(len(stems), 1, f"expected one stem, got {stems}")

        forms = ["generate", "generates", "generated", "generating", "generation"]
        stems = {stem(form) for form in forms}
        self.assertEqual(len(stems), 1, f"expected one stem, got {stems}")
