"""OCR of a scanned PDF page with any vision model behind an OpenAI-compatible endpoint (Gemini, GPT, Llama/Qwen VL
on OpenRouter or Ollama...). Same prompt, page cache and failure rules as ocr_anthropic.py."""

import httpx

from kg.semantic.llm_openai_compat import http_client, post_chat, record_usage, reply_text
from kg.semantic.ocr_anthropic import PROMPT, CachedOcr, render_page


class OpenAICompatOcr(CachedOcr):
    def __init__(self, base_url: str, model: str, api_key: str = "", client: httpx.Client | None = None,
                 render=render_page):
        super().__init__(render)
        self._client = client or http_client(base_url, api_key)
        self._model = model

    def _transcribe(self, image: str) -> str:
        body = post_chat(self._client, {
            "model": self._model,
            "temperature": 0,
            "max_tokens": 8000,
            "messages": [{"role": "user", "content": [
                {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{image}"}},
                {"type": "text", "text": PROMPT},
            ]}],
        })
        record_usage("ocr", self._model, body)
        return reply_text(body)  # a cut-off or filtered page raises: the outbox retries the parse (A15)
