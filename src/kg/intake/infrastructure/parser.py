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


def _extract_text(content: bytes) -> tuple[str, bool]:
    """Plain text, and whether blank lines mark paragraph breaks (not for PDF: they mark page breaks)."""
    if content.startswith(b"%PDF"):
        reader = pypdf.PdfReader(io.BytesIO(content))
        return "\n".join(page.extract_text() or "" for page in reader.pages), False
    return content.decode("utf-8"), True


def parse(document_id: str, content: bytes) -> list[Passage]:
    """Raises ValueError when the file is unreadable or has no text (→ ParseFailed)."""
    try:
        text, blank_line_breaks = _extract_text(content)
    except Exception as e:
        raise ValueError(f"failed to extract text: {e}") from e

    passages: list[Passage] = []
    seen: set[str] = set()
    for paragraph in _paragraphs(text, blank_line_breaks):
        for sentence in (s.strip() for s in _SENTENCE_END.split(paragraph)):
            pid = str(uuid.uuid5(uuid.UUID(document_id), sentence))
            if sentence and pid not in seen:  # a repeated sentence is one passage
                seen.add(pid)
                passages.append(Passage(pid, len(passages), sentence))
    if not passages:
        raise ValueError("no text found")
    return passages
