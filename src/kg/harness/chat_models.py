"""LangChain chat models for the Deep Agents harnesses, picked by KG_LLM_PROVIDER like the JSON gateways."""

from langchain_core.language_models import BaseChatModel

from kg.shared import settings


def chat_model(name: str, effort: str | None = None, max_tokens: int = 16000, timeout: float = 120) -> BaseChatModel:
    if settings.LLM_PROVIDER == "anthropic":
        from langchain_anthropic import ChatAnthropic

        # credentials and base URL come from ANTHROPIC_* env vars, as for AnthropicLlm
        return ChatAnthropic(model=name, max_tokens=max_tokens, effort=effort, default_request_timeout=timeout)
    from langchain_openai import ChatOpenAI

    return ChatOpenAI(model=settings.LLM_MODEL, base_url=settings.LLM_BASE_URL, api_key=settings.LLM_API_KEY or "none",
                      temperature=0, timeout=timeout)
