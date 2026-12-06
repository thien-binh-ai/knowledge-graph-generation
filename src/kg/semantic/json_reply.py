"""Reading a JSON object out of a model's reply, whatever the provider."""

import json
import re

JSON_ONLY = "\n\nReply with one JSON object and nothing else: no prose, no code fence."

_THINK = re.compile(r"<think>.*?</think>", re.DOTALL)  # reasoning models served raw (DeepSeek-R1, Qwen3) prefix one


def parse_json_object(text: str) -> dict:
    """The outermost {...} of a reply; tolerates a stray code fence, sentence or <think> block around it."""
    text = _THINK.sub("", text)
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end < start:
        raise ValueError(f"no JSON object in reply: {text[:200]!r}")
    try:
        return json.loads(text[start:end + 1])
    except json.JSONDecodeError:
        # a reply that repeats its answer ({...}\n{...}) is not one object: the first complete one is the answer
        obj, _ = json.JSONDecoder().raw_decode(text[start:])
        return obj
