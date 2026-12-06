"""LlmGateway over the Claude Messages API. Credentials and base URL come from the environment like any
Anthropic SDK client (ANTHROPIC_API_KEY or ANTHROPIC_AUTH_TOKEN, ANTHROPIC_BASE_URL), unless a provider gives them."""

import anthropic

from kg.semantic.json_reply import JSON_ONLY, parse_json_object  # noqa: F401 - parse_json_object re-exported
from kg.shared import settings, usage


def _system(system: str) -> list[dict]:
    """The system prompt is the static part of every call (rules, skills, vocabulary): cached. Below a model's
    minimum cacheable length the marker is ignored, at no cost."""
    return [{"type": "text", "text": system + JSON_ONLY, "cache_control": {"type": "ephemeral"}}]


def anthropic_client(base_url: str = "", api_key: str = "") -> anthropic.Anthropic:
    """Empty URL and key: the SDK reads ANTHROPIC_* itself. The SDK retries 429/5xx (2 retries). Its default timeout
    is 600 s per try: a request the proxy never answers then held a worker lane for half an hour; a timeout raises
    and the outbox retries it."""
    extra = {k: v for k, v in (("base_url", base_url), ("api_key", api_key)) if v}
    return anthropic.Anthropic(timeout=settings.LLM_TIMEOUT, **extra)


class AnthropicLlm:
    def __init__(self, model: str = settings.GENERATOR_MODEL, effort: str | None = settings.GENERATOR_EFFORT,
                 client=None, agent: str = "llm", base_url: str = "", api_key: str = ""):
        self._client = client or anthropic_client(base_url, api_key)
        self._model, self._effort, self._agent = model, effort, agent

    def complete_json(self, system: str, user: str) -> dict:
        if self._effort:
            response = self._client.beta.messages.create(
                model=self._model,
                max_tokens=16000,
                output_config={"effort": self._effort},  # thinking is adaptive and always on for Opus 5.5
                # on a safety decline the API re-runs the request on a fallback model it picks by category
                betas=["server-side-fallback-2026-07-01"],
                fallbacks="default",
                system=_system(system),
                messages=[{"role": "user", "content": user}],
            )
        else:
            response = self._client.messages.create(
                model=self._model,
                max_tokens=2000,
                system=_system(system),
                messages=[{"role": "user", "content": user}],
            )
        usage.record_anthropic(self._agent, getattr(response, "model", None) or self._model, getattr(response, "usage", None))
        if response.stop_reason in ("refusal", "max_tokens"):
            # raising leaves the attempt unconsumed; the outbox retries, then parks the event (A15)
            raise RuntimeError(f"Claude stopped with {response.stop_reason} (request {response._request_id})")
        return parse_json_object("".join(b.text for b in response.content if b.type == "text"))
