"""File → sentence passages. Supports UTF-8 text, Markdown, and PDF documents."""

import io
import re
import uuid

import pypdf

from kg.intake.domain.source_document import Passage

_SPLIT = re.compile(r"(?<=[.!?])\s+|\n+")


def _extract_text(content: bytes) -> str:
    """Extract plain text from UTF-8/Markdown or PDF."""
    if content.startswith(b"%PDF"):
        reader = pypdf.PdfReader(io.BytesIO(content))
        pages_text: list[str] = []
        for page in reader.pages:
            t = page.extract_text()
            if t:
                pages_text.append(t)
        return "\n\n".join(pages_text)
    return content.decode("utf-8")


def parse(document_id: str, content: bytes) -> list[Passage]:
    """Raises ValueError when the file is unreadable or has no text (→ ParseFailed)."""
    try:
        text = _extract_text(content)
    except Exception as e:
        raise ValueError(f"failed to extract text: {e}") from e

    passages: list[Passage] = []
    seen: set[str] = set()
    for sentence in (s.strip() for s in _SPLIT.split(text)):
        pid = str(uuid.uuid5(uuid.UUID(document_id), sentence))
        if sentence and pid not in seen:  # a repeated sentence is one passage
            seen.add(pid)
            passages.append(Passage(pid, len(passages), sentence))
    if not passages:
        raise ValueError("no text found")
    return passages
