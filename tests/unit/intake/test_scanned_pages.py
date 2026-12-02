"""Scanned pages only go to OCR; pages with a text layer are read as they are."""

import io
from types import SimpleNamespace

import pypdf
import pytest
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from kg.intake.infrastructure.parser import OcrFailed, _is_garbled, _is_scan, parse
from kg.semantic.ocr_anthropic import AnthropicOcr

DOC = "6f1c1d1e-0000-4000-8000-000000000000"
TEXT = "The membership fee is due on the first day of each month."  # a page with a text layer


def page_with_text(writer: pypdf.PdfWriter, line: str) -> None:
    page = writer.add_blank_page(width=300, height=200)
    font = DictionaryObject({NameObject("/Type"): NameObject("/Font"), NameObject("/Subtype"): NameObject("/Type1"),
                             NameObject("/BaseFont"): NameObject("/Helvetica")})
    page[NameObject("/Resources")] = DictionaryObject({NameObject("/Font"): DictionaryObject(
        {NameObject("/F1"): writer._add_object(font)})})
    stream = DecodedStreamObject()
    stream.set_data(f"BT /F1 10 Tf 20 150 Td ({line}) Tj ET".encode())
    page[NameObject("/Contents")] = writer._add_object(stream)


def pdf(*pages: str | None) -> bytes:
    """A PDF whose pages hold the given line, or nothing (None: a page that is only an image)."""
    w = pypdf.PdfWriter()
    for line in pages:
        page_with_text(w, line) if line else w.add_blank_page(width=300, height=200)
    out = io.BytesIO()
    w.write(out)
    return out.getvalue()


class StubOcr:
    def __init__(self, text="Plan A | Seats: 1 to 5 | Price: 10", fail=False):
        self.text, self.fail, self.pages = text, fail, []

    def page_text(self, content, page):
        self.pages.append(page)
        if self.fail:
            raise ConnectionError("LLM down")
        return self.text


def test_only_the_scanned_page_goes_to_ocr():
    ocr = StubOcr()
    passages = [p.text for p in parse(DOC, pdf(TEXT, None), ocr)]
    assert ocr.pages == [2]
    assert passages == [TEXT, "Plan A | Seats: 1 to 5 | Price: 10"]  # an OCR table row is a row


def test_text_pdf_never_calls_ocr():
    ocr = StubOcr()
    parse(DOC, pdf(TEXT, "The second page is printed text as well."), ocr)
    assert ocr.pages == []


def test_without_ocr_a_scan_only_file_fails_to_parse():
    with pytest.raises(ValueError, match="no text found"):
        parse(DOC, pdf(None))


def test_ocr_failure_is_retried_not_reported_as_an_unreadable_file():
    with pytest.raises(OcrFailed):
        parse(DOC, pdf(None), StubOcr(fail=True))


def test_ocr_request_sends_the_page_image():
    sent = {}
    reply = SimpleNamespace(stop_reason="end_turn", _request_id="r", content=[SimpleNamespace(type="text", text="ok")])
    client = SimpleNamespace(messages=SimpleNamespace(create=lambda **kw: sent.update(kw) or reply))
    ocr = AnthropicOcr("claude-sonnet-5-5", client, render=lambda content, page: b"png")
    assert ocr.page_text(b"%PDF", 3) == "ok"
    image, prompt = sent["messages"][0]["content"]
    assert image["source"]["data"] == "cG5n" and "table row" in prompt["text"]


# A text layer whose font has no Unicode map: the viewer draws it, but the extracted characters are noise
VIETNAMESE = "Điều 5. Sinh viên được xét cấp học bổng khuyến khích học tập theo từng học kỳ."
SCORES = "STT | Họ tên | Điểm | 1 | 8,5 | 9,0 | 2 | 7,25 | 8,75 | 3 | 6,0 | 7,5"


REPLACEMENT = "\N{REPLACEMENT CHARACTER}"


@pytest.mark.parametrize("text", [VIETNAMESE, TEXT, SCORES])
def test_real_text_is_read_from_its_text_layer(text):
    assert not _is_scan(text)


@pytest.mark.parametrize("text", [
    " ".join([REPLACEMENT * 5] * 6),  # replacement characters
    "".join(chr(0xE000 + i) for i in range(40)),  # private-use glyph codes
    "".join(chr(i) for i in range(1, 9)) * 4,  # control characters
    "#$%&'()*+,-./:;<=>?@[\\]^_`{|}~!#$%&'()*+ab",  # hardly any letters or digits
    VIETNAMESE[:40] + REPLACEMENT * 10,  # partly decoded: a fifth of the page is unreadable
])
def test_garbled_text_layer_counts_as_a_scan(text):
    chars = "".join(text.split())
    assert len(chars) >= 20 and _is_garbled(chars) and _is_scan(text)  # long enough: garbled, not empty


def test_garbled_page_goes_to_ocr(monkeypatch):
    import kg.intake.infrastructure.parser as parser
    layers = iter([TEXT, REPLACEMENT * 40])
    monkeypatch.setattr(parser, "_page_text", lambda page: next(layers))
    ocr = StubOcr()
    passages = [p.text for p in parse(DOC, pdf(TEXT, TEXT), ocr)]
    assert ocr.pages == [2] and passages == [TEXT, "Plan A | Seats: 1 to 5 | Price: 10"]


# Scanned pages are read in parallel (KG_OCR_PARALLEL) and put back in page order
class PageOcr:
    """Answers with the page number; early pages answer last, so order cannot come from finishing order."""

    def __init__(self, fail_on=()):
        self.fail_on = set(fail_on)

    def page_text(self, content, page):
        import time
        time.sleep(0.05 * (6 - page))
        if page in self.fail_on:
            raise ConnectionError(f"down on {page}")
        return f"Scanned page number {page} holds this sentence."


@pytest.mark.parametrize("parallel", [1, 4])
def test_scanned_pages_keep_their_page_order(monkeypatch, parallel):
    from kg.shared import settings
    monkeypatch.setattr(settings, "OCR_PARALLEL", parallel)
    passages = [p.text for p in parse(DOC, pdf(None, TEXT, None, None, None), PageOcr())]
    assert passages == ["Scanned page number 1 holds this sentence.", TEXT,
                        *(f"Scanned page number {n} holds this sentence." for n in (3, 4, 5))]


def test_parallel_ocr_reports_the_first_failing_page(monkeypatch):
    from kg.shared import settings
    monkeypatch.setattr(settings, "OCR_PARALLEL", 4)
    with pytest.raises(OcrFailed, match="page 3"):
        parse(DOC, pdf(None, None, None, None, None), PageOcr(fail_on={3, 5}))


def test_a_page_already_read_is_not_requested_again_but_a_failed_one_is():
    calls = []

    def create(**kw):
        calls.append(kw)
        cut = len(calls) == 1  # the first request is cut off, as on a model outage
        return SimpleNamespace(stop_reason="max_tokens" if cut else "end_turn", _request_id="r",
                               content=[SimpleNamespace(type="text", text="ok")])
    ocr = AnthropicOcr("claude-sonnet-5-5", SimpleNamespace(messages=SimpleNamespace(create=create)),
                       render=lambda content, page: b"png")
    with pytest.raises(RuntimeError):
        ocr.page_text(b"%PDF one", 1)
    assert ocr.page_text(b"%PDF one", 1) == "ok" and ocr.page_text(b"%PDF one", 1) == "ok" and len(calls) == 2
    ocr.page_text(b"%PDF one", 2), ocr.page_text(b"%PDF two", 1)  # another page, another file: both are read
    assert len(calls) == 4
