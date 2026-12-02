"""File → sentence passages. Supports UTF-8 text, Markdown, PDF, DOC, and DOCX documents.

PDF text comes out one visual line at a time, so lines are first re-joined into paragraphs: a wrapped
line continues the sentence above it, and the rows of a table stay together as one passage (rows joined
with "; "), so Agent 2 can find a table as a single span (A3).
"""

import io
import re
import shutil
import subprocess
import tempfile
import unicodedata
import uuid
import xml.etree.ElementTree as ET
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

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
    """A page only OCR can read: its text layer is (almost) empty (an image of text) or garbled."""
    chars = "".join(text.split())
    return len(chars) < settings.SCAN_MIN_CHARS or _is_garbled(chars)


def _unreadable(c: str) -> bool:
    """U+FFFD, private-use glyph codes, controls, or unassigned: what a font without a Unicode map yields."""
    return c == "\N{REPLACEMENT CHARACTER}" or unicodedata.category(c) in ("Co", "Cc", "Cn", "Cs")


def _is_garbled(chars: str) -> bool:
    """A text layer that does not decode to words: the embedded font maps its glyphs to no real characters.
    The viewer still draws it right, but the extracted text is noise, so the page is OCR'd instead.
    Vietnamese letters with diacritics are letters (category L) and digits count too (N), so real Vietnamese
    text and tables of numbers pass."""
    if not chars:
        return False
    bad = sum(_unreadable(c) for c in chars)
    alnum = sum(unicodedata.category(c)[0] in "LN" for c in chars)
    return bad / len(chars) > settings.GARBLED_MAX_BAD or alnum / len(chars) < settings.GARBLED_MIN_ALNUM


_W_NS = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_OLE2_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"


def _docx_paragraph_text(elem: ET.Element) -> str:
    parts: list[str] = []
    for node in elem.iter():
        if node.tag == f"{_W_NS}t" and node.text:
            parts.append(node.text)
        elif node.tag == f"{_W_NS}tab":
            parts.append(" ")
        elif node.tag in (f"{_W_NS}br", f"{_W_NS}cr"):
            parts.append("\n")
    return "".join(parts).strip()


def _docx_blocks(container: ET.Element, out: list[str]) -> None:
    for child in container:
        if child.tag == f"{_W_NS}p":
            txt = _docx_paragraph_text(child)
            if txt:
                out.append(txt)
        elif child.tag == f"{_W_NS}tbl":
            for tr in child.findall(f"{_W_NS}tr"):
                cells = []
                for tc in tr.findall(f"{_W_NS}tc"):
                    cell_parts = [t for p in tc.findall(f".//{_W_NS}p") if (t := _docx_paragraph_text(p))]
                    cell = " ".join(" ".join(cell_parts).split())
                    if cell:
                        cells.append(cell)
                if len(cells) >= 2:
                    out.append(" | ".join(cells))
                elif cells:
                    out.append(cells[0])
        elif child.tag == f"{_W_NS}sdt":
            sdt_content = child.find(f"{_W_NS}sdtContent")
            if sdt_content is not None:
                _docx_blocks(sdt_content, out)


def _extract_docx(content: bytes) -> str:
    with zipfile.ZipFile(io.BytesIO(content)) as zf:
        xml_bytes = zf.read("word/document.xml")
    root = ET.fromstring(xml_bytes)
    body = root.find(f"{_W_NS}body")
    if body is None:
        return ""
    blocks: list[str] = []
    _docx_blocks(body, blocks)
    return "\n\n".join(blocks)


def _is_docx(content: bytes) -> bool:
    if not content.startswith(b"PK\x03\x04"):
        return False
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as zf:
            return "word/document.xml" in zf.namelist()
    except zipfile.BadZipFile:
        return False


def _is_legacy_doc(content: bytes) -> bool:
    return content.startswith(_OLE2_MAGIC) or content.lstrip().startswith(b"{\\rtf")


def _extract_legacy_doc(content: bytes) -> str:
    """Convert legacy Word .doc (OLE2) / .rtf to .docx when possible (preserving tables), else plain text."""
    suffix = ".rtf" if content.lstrip().startswith(b"{\\rtf") else ".doc"
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / f"in{suffix}"
        src.write_bytes(content)
        out_docx = Path(tmp) / "out.docx"

        if textutil := shutil.which("textutil"):
            subprocess.run([textutil, "-convert", "docx", str(src), "-output", str(out_docx)],
                           check=True, capture_output=True)
            return _extract_docx(out_docx.read_bytes())

        if soffice := (shutil.which("soffice") or shutil.which("libreoffice")):
            subprocess.run([soffice, "--headless", "--convert-to", "docx", "--outdir", tmp, str(src)],
                           check=True, capture_output=True)
            converted = Path(tmp) / "in.docx"
            if converted.exists():
                return _extract_docx(converted.read_bytes())

        if antiword := (shutil.which("antiword") or shutil.which("catdoc")):
            res = subprocess.run([antiword, str(src)], check=True, capture_output=True)
            return res.stdout.decode("utf-8", errors="replace")

    raise ValueError("legacy .doc requires textutil (macOS) or libreoffice/antiword (Linux)")


def _extract_text(content: bytes, ocr: Ocr | None = None) -> tuple[str, bool]:
    """Plain text, and whether blank lines mark paragraph breaks (not for PDF: they mark page breaks).
    A PDF page with a text layer is read from it; only a scanned page goes to `ocr`, when one is given."""
    if content.startswith(b"%PDF"):
        reader = pypdf.PdfReader(io.BytesIO(content))
        pages = [_page_text(page) for page in reader.pages]
        scans = [i for i, text in enumerate(pages) if _is_scan(text)] if ocr is not None else []

        def read(i: int) -> str:
            try:
                return ocr.page_text(content, i + 1)
            except Exception as e:  # noqa: BLE001 - LLM down, refusal: retried, never parsed without the page
                raise OcrFailed(f"page {i + 1}: {e}") from e
        # One request per scanned page, and a scan is all such pages: read one after another, a 40-page scan held
        # its worker lane for many minutes. Pages are read in parallel and put back in page order, so the text is
        # the same; the first failing page (in page order) still fails the parse, which the outbox retries.
        if len(scans) > 1 and settings.OCR_PARALLEL > 1:
            with ThreadPoolExecutor(max_workers=min(settings.OCR_PARALLEL, len(scans))) as pool:
                texts = list(pool.map(read, scans))
        else:
            texts = [read(i) for i in scans]
        for i, text in zip(scans, texts):
            pages[i] = text
        return "\n".join(pages), False
    if _is_docx(content):
        return _extract_docx(content), True
    if _is_legacy_doc(content):
        return _extract_legacy_doc(content), True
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
