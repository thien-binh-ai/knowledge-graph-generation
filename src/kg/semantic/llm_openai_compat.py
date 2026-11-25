import json

import httpx

from kg.shared import settings


class OpenAICompatLlm:
    """Any OpenAI-compatible /chat/completions endpoint (Ollama, vLLM, OpenAI, ...)."""

    def __init__(self, base_url: str = settings.LLM_BASE_URL, model: str = settings.LLM_MODEL,
                 api_key: str = settings.LLM_API_KEY, timeout: float = 120):
        headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        self._client = httpx.Client(base_url=base_url, headers=headers, timeout=timeout)
        self._model = model

    def complete_json(self, system: str, user: str) -> dict:
        r = self._client.post("/chat/completions", json={
            "model": self._model,
            "temperature": 0,
            "response_format": {"type": "json_object"},
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        })
        r.raise_for_status()  # an HTTP error propagates, so the outbox retries without consuming an attempt (A15)
        return json.loads(r.json()["choices"][0]["message"]["content"])
