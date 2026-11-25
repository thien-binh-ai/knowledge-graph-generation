from types import SimpleNamespace

import pytest

from kg.semantic.llm_anthropic import AnthropicLlm, parse_json_object


class StubClient:
    def __init__(self, text, stop_reason="end_turn"):
        self.kwargs, self._reply = None, SimpleNamespace(
            stop_reason=stop_reason, _request_id="req_1",
            content=[SimpleNamespace(type="thinking", thinking=""), SimpleNamespace(type="text", text=text)])
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self._create))

    def _create(self, **kwargs):
        self.kwargs = kwargs
        return self._reply


@pytest.mark.parametrize("text", ['{"same": true}', '```json\n{"same": true}\n```', 'Sure: {"same": true}'])
def test_parse_json_object(text):
    assert parse_json_object(text) == {"same": True}


def test_request_shape_and_reply():
    client = StubClient('{"contradiction": false, "detail": ""}')
    reply = AnthropicLlm("claude-opus-5-5", "medium", client).complete_json("Check.", "Draft vs passage")
    assert reply == {"contradiction": False, "detail": ""}
    k = client.kwargs
    assert (k["model"], k["output_config"], k["fallbacks"]) == ("claude-opus-5-5", {"effort": "medium"}, "default")
    assert "thinking" not in k and k["system"].startswith("Check.") and "JSON" in k["system"]


@pytest.mark.parametrize("stop", ["refusal", "max_tokens"])
def test_incomplete_reply_raises_so_the_outbox_retries(stop):
    with pytest.raises(RuntimeError, match=stop):
        AnthropicLlm(client=StubClient("{}", stop)).complete_json("s", "u")
