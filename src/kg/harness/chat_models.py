"""LangChain chat models for the Deep Agents harnesses, resolved from a `provider:model` setting like the JSON
gateways (kg.semantic.llm_factory)."""

from langchain_core.language_models import BaseChatModel

from kg.semantic.llm_factory import resolve
from kg.shared import settings


def chat_model(spec: str, effort: str | None = None, max_tokens: int = 16000, timeout: float = 120) -> BaseChatModel:
    """Effort applies to Anthropic models only. The harness needs tool calling: a model without it fails its turns."""
    ref = resolve(spec)
    if ref.kind == "anthropic":
        from langchain_anthropic import ChatAnthropic

        # an empty URL or key: ANTHROPIC_* env vars, as for AnthropicLlm
        extra = {k: v for k, v in (("base_url", ref.base_url), ("api_key", ref.api_key)) if v}
        return ChatAnthropic(model=ref.model, max_tokens=max_tokens, effort=effort, default_request_timeout=timeout,
                             **extra)
    from langchain_openai import ChatOpenAI

    return ChatOpenAI(model=ref.model, base_url=ref.base_url, api_key=ref.api_key or "none", temperature=0,
                      timeout=timeout, max_retries=settings.LLM_RETRIES)
