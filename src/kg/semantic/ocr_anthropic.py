"""OCR of a scanned PDF page with Claude's vision (ocr_openai_compat.py: any other vision model): used only for
pages that have no text layer (intake/parser.py).
Tables come back one line per row in the form intake's table rows use, so a scanned table is read like a text one."""

import base64
import hashlib
import subprocess
import tempfile
from pathlib import Path

from kg.semantic.llm_anthropic import anthropic_client
from kg.shared import settings, usage

PROMPT = (
    "Transcribe this scanned page exactly, in its own language, keeping every accent. Plain text only, one "
    "paragraph or list item per line, in reading order; leave out page numbers, stamps and signatures. Write each "
    "table row on one line as: row label | column header: value | column header: value, repeating a merged cell "
    "on every row it covers. Write nothing else."
)


def render_page(pdf: bytes, page: int, dpi: int = 200) -> bytes:
    """PNG of one page (1-based), rendered by poppler's pdftoppm."""
    with tempfile.TemporaryDirectory() as d:
        src = Path(d) / "in.pdf"
        src.write_bytes(pdf)
        subprocess.run(["pdftoppm", "-r", str(dpi), "-gray", "-png", "-singlefile", "-f", str(page), "-l", str(page),
                        str(src), str(Path(d) / "out")], check=True, capture_output=True)
        return (Path(d) / "out.png").read_bytes()


PAGE_CACHE_MAX = 5_000  # pages kept by one OCR client


class CachedOcr:
    """A page read once is kept while the worker runs. When one page of a scan fails, the outbox retries the
    whole parse, and the same file is often uploaded again: neither asks the model for a page it already read."""

    def __init__(self, render=render_page):
        self._render = render
        self._read: dict[tuple[str, int], str] = {}  # (sha256 of the PDF, page) → its text

    def page_text(self, pdf: bytes, page: int) -> str:
        key = (hashlib.sha256(pdf).hexdigest(), page)
        if key in self._read:
            return self._read[key]
        text = self._transcribe(base64.standard_b64encode(self._render(pdf, page)).decode())
        if len(self._read) >= PAGE_CACHE_MAX:
            self._read.clear()  # shortcut: drop all when full
        self._read[key] = text
        return text

    def _transcribe(self, png_b64: str) -> str:
        raise NotImplementedError


class AnthropicOcr(CachedOcr):
    def __init__(self, model: str = settings.OCR_MODEL, client=None, render=render_page, base_url: str = "",
                 api_key: str = ""):
        super().__init__(render)
        self._client = client or anthropic_client(base_url, api_key)
        self._model = model

    def _transcribe(self, image: str) -> str:
        response = self._client.messages.create(
            model=self._model,
            max_tokens=8000,
            messages=[{"role": "user", "content": [
                {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": image}},
                {"type": "text", "text": PROMPT},
            ]}],
        )
        usage.record_anthropic("ocr", getattr(response, "model", None) or self._model, getattr(response, "usage", None))
        if response.stop_reason in ("refusal", "max_tokens"):
            # raising fails the parse event, which the outbox retries (A15)
            raise RuntimeError(f"OCR stopped with {response.stop_reason} (request {response._request_id})")
        return "".join(b.text for b in response.content if b.type == "text")
