"""LlmGateway over the Claude Messages API. Credentials and base URL come from the environment like any
Anthropic SDK client (ANTHROPIC_API_KEY or ANTHROPIC_AUTH_TOKEN, ANTHROPIC_BASE_URL)."""

import json

import anthropic

from kg.shared import settings

_JSON_ONLY = "\n\nReply with one JSON object and nothing else: no prose, no code fence."


def parse_json_object(text: str) -> dict:
    """The outermost {...} of a reply; tolerates a stray code fence or sentence around it."""
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end < start:
        raise ValueError(f"no JSON object in reply: {text[:200]!r}")
    try:
        return json.loads(text[start:end + 1])
    except json.JSONDecodeError:
        # a reply that repeats its answer ({...}\n{...}) is not one object: the first complete one is the answer
        obj, _ = json.JSONDecoder().raw_decode(text[start:])
        return obj


def _system(system: str) -> list[dict]:
    """The system prompt is the static part of every call (rules, skills, vocabulary): cached. Below a model's
    minimum cacheable length the marker is ignored, at no cost."""
    return [{"type": "text", "text": system + _JSON_ONLY, "cache_control": {"type": "ephemeral"}}]


class AnthropicLlm:
    def __init__(self, model: str = settings.CLAUDE_MODEL, effort: str | None = settings.CLAUDE_EFFORT, client=None):
        # the SDK retries 429/5xx itself (2 retries). Its default timeout is 600 s per try: a request the proxy
        # never answers then held a worker lane for half an hour; a timeout raises and the outbox retries it
        self._client = client or anthropic.Anthropic(timeout=settings.LLM_TIMEOUT)
        self._model, self._effort = model, effort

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
        if response.stop_reason in ("refusal", "max_tokens"):
            # raising leaves the attempt unconsumed; the outbox retries, then parks the event (A15)
            raise RuntimeError(f"Claude stopped with {response.stop_reason} (request {response._request_id})")
        return parse_json_object("".join(b.text for b in response.content if b.type == "text"))
