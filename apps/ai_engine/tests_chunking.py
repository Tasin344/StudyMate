"""Tests for the chunk size limit on the hard-split path.

A hard-split chunk used to be ``carry + chunk_size`` characters long, so
it exceeded the limit the embeddings are sized for, and the carried
overlap was indexed a second time.
"""

from __future__ import annotations

from django.test import SimpleTestCase

from apps.ai_engine.chunking import chunk_page


def long_unit(length: int = 900) -> str:
    """A single sentence-like unit with distinguishable content."""
    return "".join(chr(ord("a") + (i % 26)) + str(i % 10) for i in range(length))


class HardSplitChunkSizeTests(SimpleTestCase):
    def test_no_hard_split_chunk_exceeds_the_limit(self):
        text = "Short opening sentence. " + long_unit()
        chunks = chunk_page(text, 1, chunk_size=200, overlap=50)

        self.assertGreater(len(chunks), 1)
        for chunk in chunks:
            self.assertLessEqual(
                len(chunk.text),
                200,
                "a hard-split chunk is longer than the chunk size",
            )

    def test_no_chunk_exceeds_the_limit_at_the_default_settings(self):
        # The default chunk size is 900 and the default overlap 150, which
        # is the combination that produced the over-long chunk.
        from django.conf import settings

        text = "Short opening sentence. " + long_unit(2000)
        chunks = chunk_page(text, 1)

        for chunk in chunks:
            self.assertLessEqual(
                len(chunk.text),
                settings.RAG_CHUNK_SIZE,
                "a hard-split chunk is longer than the chunk size",
            )

    def test_the_chunks_still_tile_the_source_text(self):
        text = "Short opening sentence. " + long_unit()
        chunks = chunk_page(text, 1, chunk_size=200, overlap=50)

        for chunk in chunks:
            self.assertEqual(text[chunk.char_start : chunk.char_end], chunk.text)

    def test_the_overlap_is_not_a_chunk_of_its_own(self):
        text = "Short opening sentence. " + long_unit()
        chunks = chunk_page(text, 1, chunk_size=200, overlap=50)

        for previous, current in zip(chunks, chunks[1:]):
            self.assertNotEqual(
                previous.text,
                current.text,
                "the overlap was emitted twice",
            )

    def test_consecutive_chunks_overlap(self):
        text = "Short opening sentence. " + long_unit()
        chunks = chunk_page(text, 1, chunk_size=200, overlap=50)

        overlaps = [
            b.char_start < a.char_end for a, b in zip(chunks, chunks[1:])
        ]
        self.assertTrue(any(overlaps))

    def test_a_long_word_is_split_and_kept_whole(self):
        # A run of characters without a terminator is a single unit.  It
        # can be split, so it must be: the limit is not allowed to be
        # exceeded, and none of it may be dropped.
        text = "Short opening sentence. " + ("x" * 500)
        chunks = chunk_page(text, 1, chunk_size=200, overlap=50)

        self.assertTrue(chunks)
        for chunk in chunks:
            self.assertLessEqual(len(chunk.text), 200)
        # Every character of the long run is still covered by a chunk.
        covered = set()
        for chunk in chunks:
            covered.update(range(chunk.char_start, chunk.char_end))
        word_start = text.index("x" * 500)
        self.assertTrue(
            set(range(word_start, word_start + 500)).issubset(covered),
            "part of the long word was dropped",
        )
