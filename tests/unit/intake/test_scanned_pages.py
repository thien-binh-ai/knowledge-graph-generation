"""Scanned pages only go to OCR; pages with a text layer are read as they are."""

import io
from types import SimpleNamespace

import pypdf
import pytest
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from kg.intake.infrastructure.parser import OcrFailed, parse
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
