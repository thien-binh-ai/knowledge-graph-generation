"""File → sentence passages. Supports UTF-8 text, Markdown, and PDF documents.

PDF text comes out one visual line at a time, so lines are first re-joined into paragraphs: a wrapped
line continues the sentence above it, and the rows of a table stay together as one passage (rows joined
with "; "), so Agent 2 can find a table as a single span (A3).
"""

import io
import re
import uuid

import pypdf

from kg.intake.domain.source_document import Passage
from kg.intake.infrastructure.tables import rows_in_plain
from kg.semantic.ports import Ocr
from kg.shared import settings

_SENTENCE_END = re.compile(r"(?<=[.!?])\s+")
# a line that starts a new block: list items, numbered clauses, headings (Vietnamese legal text included)
_BLOCK_START = re.compile(
    r"^(?:[a-zđ]\)\s|\d+(?:\.\d+)*[.)]\s|[-–•+*]\s|#+\s|[IVXLC]+\.\s|(?:Điều|Chương|Mục|Phần)\s+[\dIVXLC]+\b)",
    re.IGNORECASE,
)
_ENDS_BLOCK = re.compile(r"[.:;!?]$")


def _is_row(line: str) -> bool:
    """A short line with a number and no closing punctuation: a table row (or table header)."""
    return len(line) <= 80 and bool(re.search(r"\d", line)) and not _ENDS_BLOCK.search(line)


def _paragraphs(text: str, blank_line_breaks: bool) -> list[str]:
    out: list[str] = []
    buf, last = "", ""
    for raw in text.split("\n"):
        line = raw.strip()
        if not line or line.isdigit():  # blank line, or a bare page number
            if blank_line_breaks and buf and line == "":
                out.append(buf)
                buf, last = "", ""
            continue
        if " | " in line:  # a table row (tables.py): a block and a passage of its own
            out += [buf, line] if buf else [line]
            buf, last = "", ""
            continue
        if not buf:
            buf = line
        elif _BLOCK_START.match(line) or _ENDS_BLOCK.search(last) or last.startswith("#"):
            out.append(buf)
            buf = line
        else:
            buf += ("; " if _is_row(last) and (_is_row(line) or len(line) <= 20) else " ") + line
        last = line
    if buf:
        out.append(buf)
    return out


def _page_text(page) -> str:
    """Plain text, with each table rewritten as one line per row (tables.py)."""
    plain = page.extract_text() or ""
    try:
        return rows_in_plain(plain, page.extract_text(extraction_mode="layout") or "")
    except Exception:  # noqa: BLE001 - a page the layout mode cannot read keeps its plain text
        return plain


class OcrFailed(RuntimeError):
    """OCR of a scanned page failed; unlike an unreadable file, this is retried."""


def _is_scan(text: str) -> bool:
    """A page whose text layer is (almost) empty: an image of text, which only OCR can read."""
    return len("".join(text.split())) < settings.SCAN_MIN_CHARS


def _extract_text(content: bytes, ocr: Ocr | None = None) -> tuple[str, bool]:
    """Plain text, and whether blank lines mark paragraph breaks (not for PDF: they mark page breaks).
    A PDF page with a text layer is read from it; only a scanned page goes to `ocr`, when one is given."""
    if content.startswith(b"%PDF"):
        reader = pypdf.PdfReader(io.BytesIO(content))
        pages = []
        for number, page in enumerate(reader.pages, 1):
            text = _page_text(page)
            if ocr is not None and _is_scan(text):
                try:
                    text = ocr.page_text(content, number)
                except Exception as e:  # noqa: BLE001 - LLM down, refusal: retried, never parsed without the page
                    raise OcrFailed(f"page {number}: {e}") from e
            pages.append(text)
        return "\n".join(pages), False
    return content.decode("utf-8"), True


def parse(document_id: str, content: bytes, ocr: Ocr | None = None) -> list[Passage]:
    """Raises ValueError when the file is unreadable or has no text (→ ParseFailed). Without `ocr`, a scanned
    page yields no passage."""
    try:
        text, blank_line_breaks = _extract_text(content, ocr)
    except OcrFailed:
        raise  # not the file's fault: the outbox retries the parse
    except Exception as e:
        raise ValueError(f"failed to extract text: {e}") from e

    passages: list[Passage] = []
    times: dict[str, int] = {}
    for paragraph in _paragraphs(text, blank_line_breaks):
        for sentence in [paragraph] if " | " in paragraph else (s.strip() for s in _SENTENCE_END.split(paragraph)):
            if not sentence:
                continue
            # A sentence can repeat with another meaning (two tables with the same rows under different headings),
            # so each occurrence is its own passage. The first keeps the id of its text, later ones add their
            # count: unchanged text keeps its ids across versions as long as the repeats stay in order.
            n = times[sentence] = times.get(sentence, 0) + 1
            pid = str(uuid.uuid5(uuid.UUID(document_id), sentence if n == 1 else f"{sentence}\x00{n}"))
            passages.append(Passage(pid, len(passages), sentence))
    if not passages:
        raise ValueError("no text found")
    return passages
