"""Scanned PDFs: pages without selectable text are read by the model (``apps.ai_engine.ocr``).

The model is faked at the SDK boundary (``GeminiClient._get_client``), so the
real request building, retries, usage accounting and JSON validation run.
Every scanned test page is an image whose width is ``200 + its page number``:
the fake model reads the page numbers of the batch it was sent from the page
sizes, the way the real model would read them from the pictures.
"""

from __future__ import annotations

import io
import json
import os
import tempfile
from types import SimpleNamespace
from unittest import mock

from django.test import SimpleTestCase, override_settings
from PIL import Image, ImageDraw
from pypdf import PdfReader, PdfWriter

from apps.ai_engine import ocr
from apps.ai_engine.extractors import ExtractionError, extract_pdf, extract_text
from apps.ai_engine.gemini_client import GeminiClient
from apps.core import usage as ai_usage

#: Settings of a machine with a Gemini key and the page reader on.
OCR_ON = dict(
    GEMINI_API_KEY="test-key",
    OPENROUTER_API_KEY="",
    AI_PROVIDER="auto",
    AI_HTTP_PROXY="",
    OCR_ENABLED=True,
    OCR_MODEL="",
    OCR_BATCH_PAGES=4,
    OCR_BATCH_MAX_BYTES=4_000_000,
    OCR_MAX_PAGES=60,
    OCR_MIN_PAGE_CHARS=32,
    OCR_REQUEST_TIMEOUT=180.0,
    OCR_CALL_DEADLINE=360.0,
    OCR_MAX_OUTPUT_TOKENS=16384,
    MAX_DOCUMENT_PAGES=300,
)


# ---------------------------------------------------------------------------
# Test PDFs
# ---------------------------------------------------------------------------
def scanned_page_pdf(number: int, text: str | None = None) -> bytes:
    """One scanned page: a picture of text, no text layer. Width = 200 + number."""
    image = Image.new("RGB", (200 + number, 300), "white")
    ImageDraw.Draw(image).text((10, 10), text or f"Scanned page {number}", fill="black")
    buffer = io.BytesIO()
    image.save(buffer, "PDF", resolution=72)
    return buffer.getvalue()


def text_page_pdf(text: str) -> bytes:
    """One page with selectable text."""
    from reportlab.lib.pagesizes import letter
    from reportlab.pdfgen import canvas

    buffer = io.BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=letter)
    pdf.setFont("Helvetica", 12)
    pdf.drawString(60, 740, text)
    pdf.showPage()
    pdf.save()
    return buffer.getvalue()


def build_pdf(layout) -> bytes:
    """A PDF from ``[("scan", n) | ("text", "...")]`` in page order."""
    writer = PdfWriter()
    for kind, value in layout:
        data = scanned_page_pdf(value) if kind == "scan" else text_page_pdf(value)
        writer.add_page(PdfReader(io.BytesIO(data)).pages[0])
    buffer = io.BytesIO()
    writer.write(buffer)
    return buffer.getvalue()


def scanned_pdf(count: int) -> bytes:
    return build_pdf([("scan", n) for n in range(1, count + 1)])


class PdfFileMixin:
    def write(self, data: bytes) -> str:
        handle, path = tempfile.mkstemp(suffix=".pdf")
        with os.fdopen(handle, "wb") as out:
            out.write(data)
        self.addCleanup(os.remove, path)
        return path


# ---------------------------------------------------------------------------
# The fake model (SDK boundary)
# ---------------------------------------------------------------------------
def transcribe_all(numbers, call_number):
    return json.dumps({"pages": [
        {"page": position, "text": f"Transcribed page {number}"} for position, number in enumerate(numbers, 1)
    ]})


class FakeModels:
    """Stands in for ``genai.Client().models``; ``handler(numbers, n)`` returns a reply or an exception."""

    def __init__(self, handler=transcribe_all):
        self.handler = handler
        self.calls: list[SimpleNamespace] = []

    def generate_content(self, *, model, contents, config):
        if isinstance(contents, str):  # summaries etc. are not part of these tests
            raise Exception("400 INVALID_ARGUMENT: text call not expected in this test")
        part, prompt = contents
        data = part.inline_data.data
        numbers = [round(float(page.mediabox.width)) - 200 for page in PdfReader(io.BytesIO(data)).pages]
        self.calls.append(SimpleNamespace(
            numbers=numbers, size=len(data), prompt=prompt, config=config, model=model,
            mime_type=part.inline_data.mime_type,
        ))
        outcome = self.handler(numbers, len(self.calls))
        if isinstance(outcome, Exception):
            raise outcome
        return SimpleNamespace(
            text=outcome, candidates=[],
            usage_metadata=SimpleNamespace(prompt_token_count=1200, candidates_token_count=80),
        )


class FakeModelMixin:
    def fake_model(self, handler=transcribe_all) -> FakeModels:
        models = FakeModels(handler)
        patcher = mock.patch.object(GeminiClient, "_get_client", return_value=SimpleNamespace(models=models))
        patcher.start()
        self.addCleanup(patcher.stop)
        sleep = mock.patch("apps.ai_engine.gemini_client.time.sleep")
        sleep.start()
        self.addCleanup(sleep.stop)
        return models


# ---------------------------------------------------------------------------
# extract_pdf with scanned pages
# ---------------------------------------------------------------------------
@override_settings(**OCR_ON)
class ScannedPdfTests(PdfFileMixin, FakeModelMixin, SimpleTestCase):
    def test_a_fully_scanned_pdf_is_transcribed_with_its_page_numbers(self):
        models = self.fake_model()
        pages = extract_pdf(self.write(scanned_pdf(3)))
        self.assertEqual(pages, [(1, "Transcribed page 1"), (2, "Transcribed page 2"), (3, "Transcribed page 3")])
        self.assertEqual(len(models.calls), 1)
        call = models.calls[0]
        self.assertEqual(call.numbers, [1, 2, 3])
        self.assertEqual(call.mime_type, "application/pdf")
        self.assertEqual(call.config.response_mime_type, "application/json")
        self.assertIsNotNone(call.config.response_schema)
        self.assertEqual(call.config.temperature, 0.0)
        self.assertEqual(call.config.max_output_tokens, 16384)
        self.assertEqual(call.config.http_options.timeout, 180_000)
        instructions = f"{call.config.system_instruction}\n{call.prompt}".lower()
        for rule in ("verbatim", "bengali", "do not summar", "table", "equation", "json"):
            self.assertIn(rule, instructions)

    @override_settings(GEMINI_TEXT_MODEL="gemini-test-text", OCR_MODEL="")
    def test_the_configured_text_model_reads_the_pages(self):
        models = self.fake_model()
        extract_pdf(self.write(scanned_pdf(1)))
        self.assertEqual(models.calls[0].model, "gemini-test-text")

    @override_settings(OCR_MODEL="gemini-ocr-override")
    def test_an_ocr_model_can_be_set(self):
        models = self.fake_model()
        extract_pdf(self.write(scanned_pdf(1)))
        self.assertEqual(models.calls[0].model, "gemini-ocr-override")

    def test_a_mixed_pdf_sends_only_the_pages_without_text(self):
        models = self.fake_model()
        path = self.write(build_pdf([
            ("text", "Photosynthesis turns light into chemical energy in the chloroplast."),
            ("scan", 2),
            ("text", "The Calvin cycle fixes carbon dioxide using RuBisCO in the stroma."),
            ("scan", 4),
        ]))
        pages = extract_pdf(path)
        self.assertEqual([call.numbers for call in models.calls], [[2, 4]])
        self.assertIn("Photosynthesis turns light", pages[0][1])
        self.assertEqual(pages[1], (2, "Transcribed page 2"))
        self.assertIn("Calvin cycle", pages[2][1])
        self.assertEqual(pages[3], (4, "Transcribed page 4"))

    def test_a_page_with_only_a_scanner_watermark_counts_as_scanned(self):
        models = self.fake_model()
        path = self.write(build_pdf([("text", "Scanned with CamScanner"), ("text", "x" * 40)]))
        pages = extract_pdf(path)
        self.assertEqual(len(models.calls), 1)
        self.assertEqual(len(models.calls[0].numbers), 1)
        self.assertEqual(pages[0][0], 1)
        self.assertRegex(pages[0][1], r"^Transcribed page \d+$")  # the model's text replaced the stamp
        self.assertEqual(pages[1], (2, "x" * 40))

    @override_settings(OCR_BATCH_PAGES=2)
    def test_pages_are_sent_in_batches_of_the_configured_size(self):
        models = self.fake_model()
        pages = extract_pdf(self.write(scanned_pdf(5)))
        self.assertEqual([call.numbers for call in models.calls], [[1, 2], [3, 4], [5]])
        self.assertEqual([number for number, _ in pages], [1, 2, 3, 4, 5])
        self.assertEqual(pages[4], (5, "Transcribed page 5"))

    @override_settings(OCR_BATCH_MAX_BYTES=1)
    def test_a_byte_budget_splits_the_batches(self):
        models = self.fake_model()
        pages = extract_pdf(self.write(scanned_pdf(3)))
        # Every page is over the budget on its own: each goes alone.
        self.assertEqual([call.numbers for call in models.calls], [[1], [2], [3]])
        self.assertEqual(pages[2], (3, "Transcribed page 3"))

    @override_settings(OCR_MAX_PAGES=2)
    def test_pages_over_the_cap_are_skipped_and_logged(self):
        models = self.fake_model()
        with self.assertLogs("studymate.ai", level="WARNING") as logs:
            pages = extract_pdf(self.write(scanned_pdf(5)))
        self.assertEqual([call.numbers for call in models.calls], [[1, 2]])
        self.assertEqual(pages, [(1, "Transcribed page 1"), (2, "Transcribed page 2"), (3, ""), (4, ""), (5, "")])
        self.assertTrue(any("3 page" in line and "skipped" in line for line in logs.output), logs.output)

    def test_bangla_is_kept_in_bengali_script(self):
        reply = json.dumps({"pages": [{"page": 1, "text": "সালোকসংশ্লেষণ হলো আলোক শক্তিকে রাসায়নিক শক্তিতে রূপান্তর।"}]})
        self.fake_model(lambda numbers, n: reply)
        pages = extract_pdf(self.write(scanned_pdf(1)))
        self.assertEqual(pages[0][1], "সালোকসংশ্লেষণ হলো আলোক শক্তিকে রাসায়নিক শক্তিতে রূপান্তর।")

    def test_extract_text_dispatches_to_the_same_path(self):
        self.fake_model()
        self.assertEqual(extract_text(self.write(scanned_pdf(1)), "pdf"), [(1, "Transcribed page 1")])

    def test_the_calls_are_reported_for_usage_accounting(self):
        self.fake_model()
        with ai_usage.track_ai_usage() as collector:
            extract_pdf(self.write(scanned_pdf(2)))
        self.assertEqual(len(collector.calls), 1)
        call = collector.calls[0]
        self.assertEqual(call.operation, "read_pdf")
        self.assertEqual((call.tokens_in, call.tokens_out), (1200, 80))
        self.assertFalse(call.estimated)

    @override_settings(MAX_DOCUMENT_PAGES=2)
    def test_a_scan_over_the_page_limit_is_not_sent(self):
        models = self.fake_model()
        with self.assertRaises(ExtractionError) as caught:
            extract_pdf(self.write(scanned_pdf(3)))
        self.assertEqual(models.calls, [])
        self.assertIn("limit is 2 pages", str(caught.exception))

    def test_blank_pages_read_by_the_model_give_the_no_text_message(self):
        self.fake_model(lambda numbers, n: json.dumps({"pages": [{"page": 1, "text": "  "}]}))
        with self.assertRaises(ExtractionError) as caught:
            extract_pdf(self.write(scanned_pdf(1)))
        self.assertEqual(str(caught.exception), "No readable text was found in this PDF.")


# ---------------------------------------------------------------------------
# No model / model failures
# ---------------------------------------------------------------------------
@override_settings(**OCR_ON)
class UnavailableReaderTests(PdfFileMixin, FakeModelMixin, SimpleTestCase):
    def assert_friendly_failure(self, models):
        with self.assertRaises(ExtractionError) as caught:
            extract_pdf(self.write(scanned_pdf(2)))
        message = str(caught.exception)
        self.assertEqual(message, ocr.UNAVAILABLE_MESSAGE)
        self.assertEqual(
            message,
            "This PDF is a scanned image and the text reader is unavailable right now. "
            "Try again later, or upload a PDF with selectable text.",
        )
        for leak in ("<!DOCTYPE", "Gemini", "403", "503", "UNAVAILABLE", "OCR"):
            self.assertNotIn(leak, message)
        return models

    @override_settings(GEMINI_API_KEY="")
    def test_without_a_key(self):
        models = self.assert_friendly_failure(self.fake_model())
        self.assertEqual(models.calls, [])

    @override_settings(OCR_ENABLED=False)
    def test_when_turned_off(self):
        models = self.assert_friendly_failure(self.fake_model())
        self.assertEqual(models.calls, [])

    @override_settings(AI_PROVIDER="local")
    def test_with_the_local_provider(self):
        models = self.assert_friendly_failure(self.fake_model())
        self.assertEqual(models.calls, [])

    def test_a_blocked_network_hides_the_provider_page(self):
        page = Exception("403 Forbidden. <!DOCTYPE html><html><title>Error 403 (Forbidden)!!1</title>")
        models = self.assert_friendly_failure(self.fake_model(lambda numbers, n: page))
        self.assertEqual(len(models.calls), 1)

    def test_a_model_that_keeps_failing(self):
        models = self.assert_friendly_failure(
            self.fake_model(lambda numbers, n: Exception("503 UNAVAILABLE. The model is overloaded."))
        )
        self.assertEqual(len(models.calls), 4)  # the client's usual retries

    def test_an_unexpected_error_in_the_reader_is_not_shown(self):
        self.fake_model()
        with mock.patch.object(ocr, "plan_batches", side_effect=RuntimeError("pypdf internals: bad xref")):
            self.assert_friendly_failure(None)

    def test_a_transient_error_is_retried(self):
        models = self.fake_model(
            lambda numbers, n: Exception("503 UNAVAILABLE") if n == 1 else transcribe_all(numbers, n)
        )
        pages = extract_pdf(self.write(scanned_pdf(2)))
        self.assertEqual(pages, [(1, "Transcribed page 1"), (2, "Transcribed page 2")])
        self.assertEqual(len(models.calls), 2)

    @override_settings(OCR_BATCH_PAGES=1)
    def test_a_rate_limit_stops_the_remaining_batches_but_keeps_what_was_read(self):
        def handler(numbers, n):
            if numbers == [1]:
                return transcribe_all(numbers, n)
            return Exception("429 RESOURCE_EXHAUSTED: quota")

        models = self.fake_model(handler)
        pages = extract_pdf(self.write(scanned_pdf(3)))
        self.assertEqual(pages, [(1, "Transcribed page 1"), (2, ""), (3, "")])
        self.assertEqual({tuple(call.numbers) for call in models.calls}, {(1,), (2,)})  # page 3 never sent

    def test_a_mixed_pdf_keeps_its_text_when_the_reader_fails(self):
        self.fake_model(lambda numbers, n: Exception("403 Forbidden <!DOCTYPE html>"))
        path = self.write(build_pdf([("text", "Mitochondria are the powerhouse of the cell."), ("scan", 2)]))
        pages = extract_pdf(path)
        self.assertIn("Mitochondria", pages[0][1])
        self.assertEqual(pages[1], (2, ""))

    def test_a_mixed_pdf_without_a_key_keeps_its_text(self):
        with override_settings(GEMINI_API_KEY=""):
            path = self.write(build_pdf([("text", "Mitochondria are the powerhouse of the cell."), ("scan", 2)]))
            pages = extract_pdf(path)
        self.assertIn("Mitochondria", pages[0][1])
        self.assertEqual(pages[1], (2, ""))


# ---------------------------------------------------------------------------
# JSON validation
# ---------------------------------------------------------------------------
@override_settings(**OCR_ON)
class ReplyValidationTests(PdfFileMixin, FakeModelMixin, SimpleTestCase):
    def test_positions_map_to_the_original_page_numbers(self):
        raw = json.dumps({"pages": [{"page": 2, "text": "second"}, {"page": 1, "text": "first"}]})
        self.assertEqual(ocr.parse_batch(raw, [7, 9]), {7: "first", 9: "second"})

    def test_fenced_json_is_accepted(self):
        raw = "```json\n" + json.dumps({"pages": [{"page": 1, "text": "hello"}]}) + "\n```"
        self.assertEqual(ocr.parse_batch(raw, [3]), {3: "hello"})

    def test_original_numbers_are_understood_when_out_of_the_position_range(self):
        raw = json.dumps({"pages": [{"page": 7, "text": "seven"}, {"page": 9, "text": "nine"}]})
        self.assertEqual(ocr.parse_batch(raw, [7, 9]), {7: "seven", 9: "nine"})

    def test_unknown_pages_are_ignored_and_split_pages_joined(self):
        raw = json.dumps({"pages": [
            {"page": 1, "text": "top half"}, {"page": 1, "text": "bottom half"}, {"page": 42, "text": "invented"},
        ]})
        self.assertEqual(ocr.parse_batch(raw, [5]), {5: "top half\n\nbottom half"})

    def test_invalid_replies_are_rejected(self):
        for raw in (
            "", "not json at all", "[]", json.dumps({"pages": "text"}), json.dumps({"page": 1, "text": "x"}),
            json.dumps({"pages": [{"page": "one", "text": "x"}]}), json.dumps({"pages": [{"page": 1}]}),
            json.dumps({"pages": [{"page": 1, "text": ["x"]}]}), json.dumps({"pages": [{"page": 99, "text": "x"}]}),
        ):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                ocr.parse_batch(raw, [1, 2])

    def test_an_invalid_batch_reply_is_retried_page_by_page(self):
        def handler(numbers, n):
            if len(numbers) > 1:
                return '{"pages": [{"page": 1, "text": "cut off in the midd'  # output ran out of tokens
            return transcribe_all(numbers, n)

        models = self.fake_model(handler)
        pages = extract_pdf(self.write(scanned_pdf(2)))
        self.assertEqual(pages, [(1, "Transcribed page 1"), (2, "Transcribed page 2")])
        self.assertEqual([call.numbers for call in models.calls], [[1, 2], [1], [2]])

    def test_a_single_page_that_stays_invalid_is_left_empty(self):
        def handler(numbers, n):
            return "nonsense" if numbers == [2] else transcribe_all(numbers, n)

        with override_settings(OCR_BATCH_PAGES=1):
            self.fake_model(handler)
            pages = extract_pdf(self.write(scanned_pdf(3)))
        self.assertEqual(pages, [(1, "Transcribed page 1"), (2, ""), (3, "Transcribed page 3")])


class PlanBatchesTests(SimpleTestCase):
    def test_pages_and_bytes_both_limit_a_batch(self):
        sizes = [(1, 100), (2, 100), (3, 100), (4, 50), (5, 10)]
        self.assertEqual(ocr.plan_batches(sizes, max_pages=10, max_bytes=250), [[1, 2], [3, 4, 5]])
        self.assertEqual(ocr.plan_batches(sizes, max_pages=2, max_bytes=10_000), [[1, 2], [3, 4], [5]])

    def test_a_page_over_the_byte_budget_goes_alone(self):
        self.assertEqual(ocr.plan_batches([(1, 10), (2, 999), (3, 10)], max_pages=4, max_bytes=100), [[1], [2], [3]])

    def test_nothing_to_plan(self):
        self.assertEqual(ocr.plan_batches([], max_pages=4, max_bytes=100), [])


@override_settings(**OCR_ON)
class NeedsReadingTests(PdfFileMixin, SimpleTestCase):
    def test_a_scan_needs_the_model(self):
        self.assertTrue(ocr.pdf_needs_reading(self.write(scanned_pdf(2))))

    def test_a_text_pdf_does_not(self):
        self.assertFalse(ocr.pdf_needs_reading(self.write(build_pdf([("text", "x" * 60)]))))

    @override_settings(GEMINI_API_KEY="")
    def test_nothing_needs_the_model_when_there_is_none(self):
        self.assertFalse(ocr.pdf_needs_reading(self.write(scanned_pdf(2))))

    def test_a_broken_file_is_left_to_the_extractor(self):
        self.assertFalse(ocr.pdf_needs_reading(self.write(b"%PDF-1.4 broken")))


#: The text layer of the reported model question paper (legacy Bangla font): vowel signs
#: before their consonants ("িবষয়" for "বিষয়"), conjuncts missing ("প্রের" for "প্রশ্নের").
GARBLED_BANGLA = ("মেডল প্রশ্নপত্র িবষয় : গিণত ( বহুপদ , সচক ও লগািরদম , ফাংশন ও ভক্টর ) সময় : ১ ঘ ১০ িমিনট "
                  "পণমান : ৫০ [ডান পােশর সংখ প্রের পণমান াপক। সকল প্রের উত্তর িদেত হেব। ] বহুিনবাচিন প্রশ্ন "
                  "১ . িনেচর কানটি চক্রক্রিমক িকন্তু প্রিতসম নয় ?")
CORRECT_BANGLA = ("সালোকসংশ্লেষণ হলো সেই প্রক্রিয়া যেখানে সবুজ উদ্ভিদ সূর্যের আলো ব্যবহার করে কার্বন ডাই-অক্সাইড ও "
                  "পানি থেকে গ্লুকোজ তৈরি করে। এই প্রক্রিয়ায় অক্সিজেন নির্গত হয়। নিচের কোনটি সঠিক?")


@override_settings(**OCR_ON)
class GarbledBanglaTests(PdfFileMixin, FakeModelMixin, SimpleTestCase):
    """A Bangla text layer in visual glyph order is read by the model like a scan."""

    def test_the_garbled_text_layer_is_recognised_and_correct_bangla_is_not(self):
        from apps.ai_engine.ocr import bangla_text_garbled, page_needs_reading

        self.assertTrue(bangla_text_garbled(GARBLED_BANGLA))
        self.assertTrue(page_needs_reading(GARBLED_BANGLA))
        self.assertFalse(bangla_text_garbled(CORRECT_BANGLA))
        self.assertFalse(page_needs_reading(CORRECT_BANGLA))
        self.assertFalse(bangla_text_garbled("Photosynthesis turns light into chemical energy."))
        self.assertFalse(bangla_text_garbled("িবষয়"))  # one stray sign is no evidence

    def test_a_garbled_bangla_page_is_read_by_the_model_and_the_others_keep_their_text(self):
        from pypdf import PageObject

        models = self.fake_model()
        texts = {201: "Photosynthesis turns light into chemical energy in the chloroplast.", 202: GARBLED_BANGLA,
                 203: CORRECT_BANGLA}
        original = PageObject.extract_text

        def extract(page, *args, **kwargs):
            return texts.get(round(float(page.mediabox.width)), original(page, *args, **kwargs))

        path = self.write(scanned_pdf(3))
        with mock.patch.object(PageObject, "extract_text", extract):
            pages = extract_pdf(path)
        self.assertEqual([call.numbers for call in models.calls], [[2]])
        self.assertEqual(pages[1], (2, "Transcribed page 2"))
        self.assertIn("Photosynthesis", pages[0][1])
        self.assertIn("সালোকসংশ্লেষণ", pages[2][1])

    @override_settings(GEMINI_API_KEY="")
    def test_without_the_model_the_garbled_text_is_kept(self):
        from pypdf import PageObject

        path = self.write(scanned_pdf(1))
        with mock.patch.object(PageObject, "extract_text", lambda page, *a, **k: GARBLED_BANGLA):
            pages = extract_pdf(path)
        self.assertIn("িবষয়", pages[0][1])

    def _garbled_layer(self, path, **kwargs):
        from pypdf import PageObject

        with mock.patch.object(PageObject, "extract_text", lambda page, *a, **k: GARBLED_BANGLA):
            return extract_pdf(path, **kwargs)

    def test_reprocessing_while_the_model_is_busy_keeps_the_earlier_good_reading(self):
        # Seen live: a re-read during a 503 replaced the model's clean Bangla with the garbled layer.
        self.fake_model(lambda numbers, n: Exception("503 UNAVAILABLE. The model is overloaded."))
        pages = self._garbled_layer(self.write(scanned_pdf(1)), previous={1: CORRECT_BANGLA})
        self.assertEqual(pages, [(1, CORRECT_BANGLA)])

    @override_settings(GEMINI_API_KEY="")
    def test_reprocessing_without_the_model_keeps_the_earlier_good_reading(self):
        pages = self._garbled_layer(self.write(scanned_pdf(1)), previous={1: CORRECT_BANGLA})
        self.assertEqual(pages, [(1, CORRECT_BANGLA)])

    def test_an_earlier_garbled_reading_is_no_better_than_the_text_layer(self):
        self.fake_model(lambda numbers, n: Exception("503 UNAVAILABLE. The model is overloaded."))
        pages = self._garbled_layer(self.write(scanned_pdf(1)), previous={1: "িবষয় েপৗর িনবর্াচন"})
        self.assertIn("িবষয়", pages[0][1])
        self.assertTrue(pages[0][1].startswith(GARBLED_BANGLA.split()[0]))

    def test_a_new_reading_replaces_the_earlier_one(self):
        self.fake_model()
        pages = self._garbled_layer(self.write(scanned_pdf(1)), previous={1: CORRECT_BANGLA})
        self.assertEqual(pages, [(1, "Transcribed page 1")])

    def test_formulas_read_from_the_page_are_written_as_plain_text(self):
        models = self.fake_model(lambda numbers, n: json.dumps({"pages": [
            {"page": 1, "text": "৮. D বিন্দুর অবস্থান ভেক্টর কোনটি? (ক) \\frac{\\vec{a} + \\vec{b}}{2}"}]}))
        pages = extract_pdf(self.write(scanned_pdf(1)))
        self.assertEqual(len(models.calls), 1)
        self.assertEqual(pages[0][1], "৮. D বিন্দুর অবস্থান ভেক্টর কোনটি? (ক) (a⃗ + b⃗)/2")

