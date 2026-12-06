"""Turns a model setting into an LLM gateway, an OCR or a LangChain chat model, whatever the provider.

A model setting is `provider:model` (`gemini:gemini-2.5-flash`, `anthropic:claude-opus-5.5`, `ollama:qwen2.5:14b`);
a bare name, or one whose prefix is no known provider (`qwen2.5:14b`), goes to KG_LLM_PROVIDER. Providers and
their URLs and keys are settings.PROVIDERS."""

from dataclasses import dataclass

from kg.shared import settings


@dataclass(frozen=True)
class ModelRef:
    provider: str
    kind: str  # anthropic | openai
    model: str
    base_url: str
    api_key: str


def resolve(spec: str) -> ModelRef:
    spec = spec.strip()
    head, sep, rest = spec.partition(":")
    if sep and rest and head.strip().lower() in settings.PROVIDERS:
        name, model = head.strip().lower(), rest.strip()
    else:
        name, model = settings.LLM_PROVIDER, spec
    provider = settings.PROVIDERS.get(name)
    if provider is None:
        raise ValueError(f"unknown LLM provider {name!r} for model {spec!r}: use one of "
                         f"{sorted(settings.PROVIDERS)} or declare KG_PROVIDER_{name.upper()}_BASE_URL")
    if provider["type"] not in ("anthropic", "openai"):
        raise ValueError(f"KG_PROVIDER_{name.upper()}_TYPE must be anthropic or openai, not {provider['type']!r}")
    return ModelRef(name, provider["type"], model, provider["base_url"], provider["api_key"])


def make_llm(spec: str, effort: str | None = None, agent: str = "llm"):
    """An LlmGateway. Effort applies to Anthropic models only; other providers use their own default."""
    ref = resolve(spec)
    if ref.kind == "anthropic":
        from kg.semantic.llm_anthropic import AnthropicLlm

        return AnthropicLlm(ref.model, effort, agent=agent, base_url=ref.base_url, api_key=ref.api_key)
    from kg.semantic.llm_openai_compat import OpenAICompatLlm

    return OpenAICompatLlm(ref.base_url, ref.model, ref.api_key, agent=agent)


def make_ocr(spec: str):
    """An Ocr, or None when OCR is off (`off`, `none` or empty): a scanned page then yields no passage."""
    if spec.strip().lower() in ("", "off", "none", "false"):
        return None
    ref = resolve(spec)
    if ref.kind == "anthropic":
        from kg.semantic.ocr_anthropic import AnthropicOcr

        return AnthropicOcr(ref.model, base_url=ref.base_url, api_key=ref.api_key)
    from kg.semantic.ocr_openai_compat import OpenAICompatOcr

    return OpenAICompatOcr(ref.base_url, ref.model, ref.api_key)
