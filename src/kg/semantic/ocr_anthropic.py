"""OCR of a scanned PDF page with Claude's vision: used only for pages that have no text layer (intake/parser.py).
Tables come back one line per row in the form intake's table rows use, so a scanned table is read like a text one."""

import base64
import subprocess
import tempfile
from pathlib import Path

import anthropic

from kg.shared import settings

_PROMPT = (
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


class AnthropicOcr:
    def __init__(self, model: str = settings.OCR_CLAUDE_MODEL, client=None, render=render_page):
        self._client = client or anthropic.Anthropic()
        self._model, self._render = model, render

    def page_text(self, pdf: bytes, page: int) -> str:
        image = base64.standard_b64encode(self._render(pdf, page)).decode()
        response = self._client.messages.create(
            model=self._model,
            max_tokens=8000,
            messages=[{"role": "user", "content": [
                {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": image}},
                {"type": "text", "text": _PROMPT},
            ]}],
        )
        if response.stop_reason in ("refusal", "max_tokens"):
            # raising fails the parse event, which the outbox retries (A15)
            raise RuntimeError(f"OCR stopped with {response.stop_reason} (request {response._request_id})")
        return "".join(b.text for b in response.content if b.type == "text")
