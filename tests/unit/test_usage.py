from types import SimpleNamespace

import pytest

from kg.semantic.llm_anthropic import AnthropicLlm
from kg.shared import usage


@pytest.mark.parametrize("model, expected", [
    ("claude-opus-5-5", (4.0, 20.0, 0.20, 5.0)),
    ("claude-opus-5.5", (4.0, 20.0, 0.20, 5.0)),  # the settings default spells it with a dot
    ("claude-opus-5", (5.0, 25.0, 0.50, 6.25)),  # not mistaken for opus-5-5
    ("claude-sonnet-4-6", (3.0, 15.0, 0.30, 3.75)),
    ("claude-3-5-haiku-latest", (0.80, 4.0, 0.08, 1.0)),
    ("qwen2.5:14b-instruct", None),
])
def test_price_of(model, expected):
    assert usage.price_of(model) == expected


def test_cost_usd():
    assert usage.cost_usd("claude-sonnet-5-5", 1_000_000, 100_000, 0, 0) == pytest.approx(3.0)
    assert usage.cost_usd("local-model", 10, 10, 0, 0) is None


def test_anthropic_call_records_its_usage(monkeypatch):
    seen = []
    monkeypatch.setattr(usage, "record", lambda *a: seen.append(a))
    reply = SimpleNamespace(stop_reason="end_turn", _request_id="r", model="claude-opus-5-5",
                            usage=SimpleNamespace(input_tokens=10, output_tokens=5, cache_read_input_tokens=100,
                                                  cache_creation_input_tokens=0),
                            content=[SimpleNamespace(type="text", text="{}")])
    client = SimpleNamespace(beta=SimpleNamespace(messages=SimpleNamespace(create=lambda **k: reply)))
    AnthropicLlm("claude-opus-5-5", "low", client, agent="critic").complete_json("s", "u")
    assert seen == [("critic", "claude-opus-5-5", 10, 5, 100, 0)]


def test_record_is_off_without_an_engine():
    usage.configure(None)
    usage.record("x", "claude-opus-5-5", 1, 1)  # no engine: nothing to write, no error


def test_model_prices_from_env(monkeypatch):
    from kg.shared import settings

    assert settings._prices("my-Model.1=1/5/0.1/1.25, bad=1/2, x=a/b/c/d") == {"my-model-1": (1.0, 5.0, 0.1, 1.25)}
    monkeypatch.setattr(settings, "MODEL_PRICES", {"my-model": (1.0, 5.0, 0.1, 1.25), "claude-opus-5-5": (1, 1, 1, 1)})
    assert usage.price_of("my-model-2026") == (1.0, 5.0, 0.1, 1.25)
    assert usage.price_of("claude-opus-5.5") == (1, 1, 1, 1)
