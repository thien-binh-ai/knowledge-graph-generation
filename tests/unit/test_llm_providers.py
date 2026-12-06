import json

import httpx
import pytest

from kg.harness.chat_models import chat_model
from kg.semantic import llm_openai_compat
from kg.semantic.llm_anthropic import AnthropicLlm
from kg.semantic.llm_factory import make_llm, make_ocr, resolve
from kg.semantic.llm_openai_compat import OpenAICompatLlm
from kg.semantic.ocr_anthropic import AnthropicOcr
from kg.semantic.ocr_openai_compat import OpenAICompatOcr
from kg.shared import settings

PROVIDERS = {
    "anthropic": {"type": "anthropic", "base_url": "", "api_key": ""},
    "gemini": {"type": "openai", "base_url": "https://gemini.test/v1", "api_key": "g-key"},
    "ollama": {"type": "openai", "base_url": "http://localhost:11434/v1", "api_key": ""},
}


@pytest.fixture(autouse=True)
def providers(monkeypatch):
    monkeypatch.setattr(settings, "PROVIDERS", PROVIDERS)
    monkeypatch.setattr(settings, "LLM_PROVIDER", "anthropic")


@pytest.mark.parametrize("spec, provider, model", [
    ("gemini:gemini-2.5-flash", "gemini", "gemini-2.5-flash"),
    ("claude-opus-5.5", "anthropic", "claude-opus-5.5"),  # bare: KG_LLM_PROVIDER
    ("ollama:qwen2.5:14b-instruct", "ollama", "qwen2.5:14b-instruct"),
    ("qwen2.5:14b-instruct", "anthropic", "qwen2.5:14b-instruct"),  # `qwen2.5` is no provider
    (" Gemini : gemini-2.0 ", "gemini", "gemini-2.0"),
])
def test_resolve(spec, provider, model):
    ref = resolve(spec)
    assert (ref.provider, ref.model) == (provider, model)


def test_resolve_unknown_default_provider(monkeypatch):
    monkeypatch.setattr(settings, "LLM_PROVIDER", "nope")
    with pytest.raises(ValueError, match="KG_PROVIDER_NOPE_BASE_URL"):
        resolve("some-model")


def test_make_llm_and_ocr_pick_the_provider():
    assert isinstance(make_llm("gemini:gemini-2.5-flash"), OpenAICompatLlm)
    assert isinstance(make_llm("anthropic:claude-sonnet-5.5", None), AnthropicLlm)
    assert isinstance(make_ocr("gemini:gemini-2.5-flash"), OpenAICompatOcr)
    assert isinstance(make_ocr("claude-sonnet-5.5"), AnthropicOcr)
    assert make_ocr("off") is None and make_ocr("") is None


def test_chat_model_pick_the_provider():
    m = chat_model("gemini:gemini-2.5-flash")
    assert type(m).__name__ == "ChatOpenAI" and m.model_name == "gemini-2.5-flash"
    assert "gemini.test" in str(m.openai_api_base)
    assert type(chat_model("anthropic:claude-sonnet-5.5")).__name__ == "ChatAnthropic"


def test_providers_from_env(monkeypatch):
    monkeypatch.setenv("KG_PROVIDER_MYLAB_BASE_URL", "http://lab:8000/v1")
    monkeypatch.setenv("KG_PROVIDER_MYLAB_API_KEY", "k")
    monkeypatch.setenv("KG_PROVIDER_GEMINI_API_KEY", "override")
    p = settings._providers()
    assert p["mylab"] == {"type": "openai", "base_url": "http://lab:8000/v1", "api_key": "k"}
    assert p["gemini"]["api_key"] == "override" and p["gemini"]["base_url"].startswith("https://generativelanguage")


def test_role_model_fallbacks(monkeypatch):
    monkeypatch.delenv("KG_CHECK_MODEL", raising=False)
    monkeypatch.setenv("KG_CHECK_CLAUDE_MODEL", "claude-old")
    assert settings._model("KG_CHECK_MODEL", "KG_CHECK_CLAUDE_MODEL", "d") == "claude-old"
    monkeypatch.setattr(settings, "LLM_PROVIDER", "gemini")
    monkeypatch.setattr(settings, "LLM_MODEL", "gemini-2.5-flash")
    assert settings._model("KG_CHECK_MODEL", "KG_CHECK_CLAUDE_MODEL", "d") == "gemini-2.5-flash"
    monkeypatch.setenv("KG_CHECK_MODEL", "groq:llama-3.3-70b")
    assert settings._model("KG_CHECK_MODEL", "KG_CHECK_CLAUDE_MODEL", "d") == "groq:llama-3.3-70b"


def _client(handler):
    return httpx.Client(base_url="http://llm.test/v1", transport=httpx.MockTransport(handler))


def _reply(content, finish="stop"):
    return httpx.Response(200, json={"model": "m", "choices": [{"finish_reason": finish, "message": {"content": content}}],
                                     "usage": {"prompt_tokens": 10, "completion_tokens": 5}})


def test_openai_compat_retries_rate_limits(monkeypatch):
    monkeypatch.setattr(llm_openai_compat.time, "sleep", lambda s: None)
    calls = []

    def handler(request):
        calls.append(json.loads(request.content))
        return httpx.Response(429, headers={"retry-after": "1"}) if len(calls) < 3 else _reply('{"ok": true}')

    assert OpenAICompatLlm(model="m", client=_client(handler)).complete_json("s", "u") == {"ok": True}
    assert len(calls) == 3 and calls[0]["response_format"] == {"type": "json_object"}
    assert "JSON object" in calls[0]["messages"][0]["content"]


def test_openai_compat_drops_json_mode_when_rejected():
    calls = []

    def handler(request):
        body = json.loads(request.content)
        calls.append(body)
        return httpx.Response(400, json={"error": "no json mode"}) if "response_format" in body else \
            _reply('<think>maybe {x}</think>Sure: ```json\n{"same": false}\n```')

    llm = OpenAICompatLlm(model="m", client=_client(handler))
    assert llm.complete_json("s", "u") == {"same": False}
    assert llm.complete_json("s", "u") == {"same": False}
    assert ["response_format" in c for c in calls] == [True, False, False]  # remembered


def test_openai_compat_raises_on_cut_off_reply():
    with pytest.raises(RuntimeError, match="length"):
        OpenAICompatLlm(model="m", client=_client(lambda r: _reply('{"a"', "length"))).complete_json("s", "u")


def test_openai_compat_ocr_sends_the_page_image_and_caches():
    calls = []

    def handler(request):
        calls.append(json.loads(request.content))
        return _reply("Row | col: 1")

    ocr = OpenAICompatOcr("http://llm.test/v1", "gemini-2.5-flash", client=_client(handler), render=lambda pdf, p: b"png")
    assert ocr.page_text(b"%PDF", 1) == "Row | col: 1"
    assert ocr.page_text(b"%PDF", 1) == "Row | col: 1"
    assert len(calls) == 1
    image = calls[0]["messages"][0]["content"][0]
    assert image["type"] == "image_url" and image["image_url"]["url"] == "data:image/png;base64,cG5n"


@pytest.mark.parametrize("raw, value", [
    ("      # e.g. anthropic:claude-opus-5.5", ""),
    ("low  # low | medium", "low"),
    ("gemini:gemini-2.5-flash # cheap", "gemini:gemini-2.5-flash"),
    ("pa#ss", "pa#ss"),  # no space before #: part of the value
    ('"a # b"  # note', "a # b"),
    ("'x'", "x"),
])
def test_dotenv_inline_comments(raw, value):
    assert settings._dotenv_value(raw) == value
