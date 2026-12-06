"""LlmGateway over any OpenAI-compatible /chat/completions endpoint: Gemini, OpenRouter, Groq, DeepSeek, OpenAI,
Ollama, vLLM, LM Studio... Free tiers rate-limit hard, so 429 and 5xx are retried here with backoff."""

import logging
import time

import httpx

from kg.semantic.json_reply import JSON_ONLY, parse_json_object
from kg.shared import settings, usage

log = logging.getLogger("kg.llm")
_RETRY_STATUS = {408, 409, 429, 500, 502, 503, 504}
_MAX_WAIT = 60.0  # seconds; a longer Retry-After is the outbox's to wait out


def http_client(base_url: str, api_key: str, timeout: float | None = None) -> httpx.Client:
    headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
    return httpx.Client(base_url=base_url, headers=headers, timeout=timeout or settings.LLM_TIMEOUT)


def _wait(response: httpx.Response, attempt: int) -> float:
    try:
        return min(_MAX_WAIT, float(response.headers.get("retry-after", "")))
    except ValueError:
        return min(_MAX_WAIT, 2.0 * 2 ** attempt)


def post_chat(client: httpx.Client, body: dict, retries: int | None = None) -> dict:
    """One /chat/completions call. A 429/5xx is retried; any other HTTP error propagates, so the outbox retries the
    event without consuming an attempt (A15)."""
    retries = settings.LLM_RETRIES if retries is None else retries
    for attempt in range(retries + 1):
        r = client.post("/chat/completions", json=body)
        if r.status_code in _RETRY_STATUS and attempt < retries:
            wait = _wait(r, attempt)
            log.info("LLM endpoint answered %s, retrying in %.0fs", r.status_code, wait)
            time.sleep(wait)
            continue
        r.raise_for_status()
        return r.json()
    raise AssertionError("unreachable")


def reply_text(body: dict) -> str:
    """The text of the first choice; raises when the reply was cut off or filtered."""
    choice = (body.get("choices") or [{}])[0]
    if choice.get("finish_reason") in ("length", "content_filter"):
        raise RuntimeError(f"model stopped with {choice['finish_reason']}")
    content = (choice.get("message") or {}).get("content") or ""
    if isinstance(content, list):  # some servers return content parts
        content = "".join(p.get("text", "") for p in content if isinstance(p, dict))
    return content


def record_usage(agent: str, model: str, body: dict) -> None:
    u = body.get("usage") or {}
    cached = (u.get("prompt_tokens_details") or {}).get("cached_tokens") or 0
    prompt = u.get("prompt_tokens", 0) or 0
    usage.record(agent, body.get("model") or model, max(0, prompt - cached), u.get("completion_tokens", 0) or 0,
                 cached)


class OpenAICompatLlm:
    def __init__(self, base_url: str = settings.LLM_BASE_URL, model: str = settings.LLM_MODEL,
                 api_key: str = settings.LLM_API_KEY, timeout: float | None = None, agent: str = "llm",
                 client: httpx.Client | None = None):
        self._client = client or http_client(base_url, api_key, timeout)
        self._model, self._agent = model, agent
        self._json_mode = True  # turned off for good once the endpoint rejects response_format

    def complete_json(self, system: str, user: str) -> dict:
        body = {
            "model": self._model,
            "temperature": 0,
            "messages": [{"role": "system", "content": system + JSON_ONLY}, {"role": "user", "content": user}],
        }
        if self._json_mode:
            try:
                reply = post_chat(self._client, {**body, "response_format": {"type": "json_object"}})
            except httpx.HTTPStatusError as err:
                if err.response.status_code not in (400, 422):
                    raise
                # an endpoint or model without JSON mode: the prompt alone asks for JSON
                log.info("%s rejected response_format; asking for JSON in the prompt only", self._model)
                self._json_mode = False
                reply = post_chat(self._client, body)
        else:
            reply = post_chat(self._client, body)
        record_usage(self._agent, self._model, reply)
        return parse_json_object(reply_text(reply))
