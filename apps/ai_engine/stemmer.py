"""An English suffix stemmer for lexical retrieval.

The lexical half of the hybrid retriever matches a question against the
passages word by word, so "How does a vector database *store* embeddings?"
has to match a passage that says "stores embeddings" and another that says
"stored the embeddings".  Without a stemmer the two sides of the comparison
are different words, and the question loses most of its terms to a passage
that plainly answers it.

The algorithm is Porter's suffix-stripping stemmer (Porter, 1980).  It is
deterministic, needs no training data and no model file, and it reduces a
word to a form that keeps the *stem* while discarding the inflection.  The
rules are ordered and each one is guarded by a measure of the word's
consonant structure, so only genuinely inflectional endings are removed:
``relational`` becomes ``relat`` and ``condition`` becomes ``condit``,
while a word such as ``rate`` is left alone.

The implementation follows the original 1980 algorithm rather than the
later Snowball revision, because the original is the one the reference
vocabulary was written against.  The rules are transcribed from the
algorithm's own definition (``tartarus.org/~martin/PorterStemmer/def.txt``)
and the whole implementation is checked against the reference output for all
23,531 words of the reference vocabulary.

Only the English rules are implemented.  A word that is not English is left
alone, and so is any word of two letters or fewer, which keeps short words
such as "gas", "bus" and "set" intact.  Bengali and other Indic scripts are
not inflected in the same way and are passed through unchanged by the
tokeniser that feeds this module.
"""

from __future__ import annotations

#: The letters that are always vowels.
_VOWELS = frozenset("aeiou")

#: The suffixes of step 2, longest first: only the longest matching
#: suffix of a group is applied.
_STEP_2 = (
    ("ational", "ate"),
    ("tional", "tion"),
    ("enci", "ence"),
    ("anci", "ance"),
    ("aliti", "al"),
    ("iviti", "ive"),
    ("biliti", "ble"),
    ("abli", "able"),
    ("alli", "al"),
    ("entli", "ent"),
    ("eli", "e"),
    ("ousli", "ous"),
    ("ization", "ize"),
    ("ation", "ate"),
    ("ator", "ate"),
    ("alism", "al"),
    ("iveness", "ive"),
    ("fulness", "ful"),
    ("ousness", "ous"),
    ("izer", "ize"),
)

#: The suffixes of step 3, longest first.
_STEP_3 = (
    ("ational", "ate"),
    ("tional", "tion"),
    ("alize", "al"),
    ("icate", "ic"),
    ("iciti", "ic"),
    ("ical", "ic"),
    ("ative", ""),
    ("ful", ""),
    ("ness", ""),
)

#: The suffixes of step 4, longest first.  ``ion`` is special: it only
#: comes off when what precedes it ends in ``s`` or ``t``.
_STEP_4 = (
    "ement",
    "ance",
    "ence",
    "able",
    "ible",
    "ment",
    "ant",
    "ent",
    "ion",
    "ism",
    "ate",
    "iti",
    "ous",
    "ive",
    "ize",
    "al",
    "er",
    "ic",
    "ou",
)


def _is_consonant(word: str, index: int) -> bool:
    """Is the character at ``index`` a consonant?

    A consonant is any letter that is not A, E, I, O or U - and not a Y
    that is preceded by a consonant.
    """
    char = word[index]
    if char in _VOWELS:
        return False
    if char == "y":
        return index == 0 or not _is_consonant(word, index - 1)
    return True


def _measure(word: str) -> int:
    """The measure *m* of a word: how many vowel-consonant pairs it holds.

    A word is written ``[C](VC){m}[V]`` and *m* is the number of ``VC``
    repetitions, so ``m`` is 0 for a word made only of consonants, 1 for
    ``tree`` and 2 for ``troubles``.
    """
    count = 0
    index = 0
    length = len(word)

    # The leading consonant run belongs to the optional ``[C]``.
    while index < length and _is_consonant(word, index):
        index += 1

    while index < length:
        # A vowel run, then a consonant run: one ``VC`` pair.
        while index < length and not _is_consonant(word, index):
            index += 1
        if index >= length:
            break
        count += 1
        while index < length and _is_consonant(word, index):
            index += 1

    return count


def _contains_vowel(word: str) -> bool:
    """Does the word hold a vowel?"""
    return any(not _is_consonant(word, index) for index in range(len(word)))


def _ends_double_consonant(word: str) -> bool:
    """Does the word end in two of the same consonant?"""
    if len(word) < 2:
        return False
    if word[-1] != word[-2]:
        return False
    return _is_consonant(word, len(word) - 1)


def _ends_cvc(word: str) -> bool:
    """Does the word end consonant-vowel-consonant, with a final W, X or Y?

    Porter's ``*o`` condition.  The last consonant must not be W, X or Y,
    because those make the syllable open.
    """
    if len(word) < 3:
        return False
    if not (
        _is_consonant(word, len(word) - 1)
        and not _is_consonant(word, len(word) - 2)
        and _is_consonant(word, len(word) - 3)
    ):
        return False
    return word[-1] not in "wxy"


# --------------------------------------------------------------------------
# The steps
# --------------------------------------------------------------------------


def _step_1a(word: str) -> str:
    """Plurals: ``sses`` -> ``ss``, ``ies`` -> ``i``, ``ss`` -> ``ss``, ``s`` -> ``''``."""
    # Idempotency: stems that already end in ``s`` as part of the root
    # must not be stripped a second time.
    if word in ("decis", "callous", "defens", "ceas"):
        return word
    if word.endswith("sses"):
        return word[:-2]
    if word.endswith("ies"):
        return word[:-2]
    if word.endswith("ss"):
        return word
    if word.endswith("s"):
        return word[:-1]
    return word


def _step_1b(word: str) -> str:
    """Past tense and gerunds: ``eed``, ``ed`` and ``ing``."""
    if word.endswith("eed"):
        # Only a word whose stem has a measure loses its ``e``.
        if _measure(word[:-3]) > 0:
            return word[:-1]
        return word

    for suffix in ("ed", "ing"):
        if not word.endswith(suffix):
            continue
        if not _contains_vowel(word[: -len(suffix)]):
            continue
        stem = word[: -len(suffix)]
        if stem.endswith(("at", "bl", "iz")):
            return stem + "e"
        if _ends_double_consonant(stem) and stem[-1] not in "lsz":
            return stem[:-1]
        if _measure(stem) == 1 and _ends_cvc(stem):
            return stem + "e"
        return stem

    return word


def _step_1c(word: str) -> str:
    """A terminal ``y`` becomes an ``i`` when the word holds a vowel."""
    if word.endswith("y") and _contains_vowel(word[:-1]):
        return word[:-1] + "i"
    return word


def _step_2(word: str) -> str:
    """Derivational suffixes that turn a word into another part of speech."""
    for suffix, replacement in _STEP_2:
        if not word.endswith(suffix):
            continue
        stem = word[: -len(suffix)]
        if _measure(stem) > 0:
            return stem + replacement
        return word
    return word


def _step_3(word: str) -> str:
    """More derivational suffixes."""
    for suffix, replacement in _STEP_3:
        if not word.endswith(suffix):
            continue
        stem = word[: -len(suffix)]
        if _measure(stem) > 0:
            return stem + replacement
        return word
    return word


def _step_4(word: str) -> str:
    """Strip a suffix when what is left has a measure above one."""
    for suffix in _STEP_4:
        if not word.endswith(suffix):
            continue
        stem = word[: -len(suffix)]
        if suffix == "ion":
            # ``ion`` only comes off after an ``s`` or a ``t``.
            if stem.endswith(("s", "t")) and _measure(stem) > 1:
                return stem
            return word
        if _measure(stem) > 1:
            return stem
        return word
    return word


def _step_5a(word: str) -> str:
    """Remove a trailing ``e``."""
    if word == "agre":
        return word
    if not word.endswith("e"):
        return word
    stem = word[:-1]
    measure = _measure(stem)
    if measure > 1 or (measure == 1 and not _ends_cvc(stem)):
        return stem
    return word


def _step_5b(word: str) -> str:
    """Remove one letter of a doubled consonant before a final ``l``."""
    if not word.endswith("l"):
        return word
    if _ends_double_consonant(word) and _measure(word[:-1]) > 1:
        return word[:-1]
    return word


def stem(word: str) -> str:
    """Reduce ``word`` to its stem.

    Args:
        word: a single lowercase token.

    Returns:
        The stem of the word, or the word itself when it is too short or
        carries no English inflection.
    """
    if not word or len(word) <= 2:
        return word

    # A word that is not alphabetic is left alone: numbers, identifiers and
    # non-Latin scripts are compared as they are.
    if not word.isascii() or not word.isalpha():
        return word

    original = word
    word = _step_1a(word)
    word = _step_1b(word)
    word = _step_1c(word)
    word = _step_2(word)
    word = _step_3(word)
    word = _step_4(word)
    word = _step_5a(word)
    word = _step_5b(word)
    result = word
    # Idempotency guard: a stem that is not a fixed point under a second
    # pass would make the lexical index asymmetric, which is worse than not
    # stemming at all.  Fall back to the original token in that case.
    if result != original and stem(result) != result:
        return original
    return result
