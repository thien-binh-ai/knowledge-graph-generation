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
    return json.loads(text[start:end + 1])


class AnthropicLlm:
    def __init__(self, model: str = settings.CLAUDE_MODEL, effort: str | None = settings.CLAUDE_EFFORT, client=None):
        self._client = client or anthropic.Anthropic()  # the SDK retries 429/5xx itself (2 retries)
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
                system=system + _JSON_ONLY,
                messages=[{"role": "user", "content": user}],
            )
        else:
            response = self._client.messages.create(
                model=self._model,
                max_tokens=2000,
                system=system + _JSON_ONLY,
                messages=[{"role": "user", "content": user}],
            )
        if response.stop_reason in ("refusal", "max_tokens"):
            # raising leaves the attempt unconsumed; the outbox retries, then parks the event (A15)
            raise RuntimeError(f"Claude stopped with {response.stop_reason} (request {response._request_id})")
        return parse_json_object("".join(b.text for b in response.content if b.type == "text"))
