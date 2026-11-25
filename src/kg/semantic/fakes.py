"""Deterministic stand-ins for the models, for tests and local runs without a GPU or LLM."""

import hashlib
import math
import re

from kg.shared import settings


def tokens(text: str) -> list[str]:
    return re.findall(r"\w+", text.lower())


class FakeEmbedder:
    """Bag-of-words hashed into EMBED_DIM buckets: identical text → cosine 1, shared words → high cosine."""

    model_name = "fake-bow"
    down = False

    def embed(self, texts: list[str]) -> list[list[float]]:
        if self.down:
            raise ConnectionError("embedder down")
        return [self._one(t) for t in texts]

    def _one(self, text: str) -> list[float]:
        v = [0.0] * settings.EMBED_DIM
        for tok in tokens(text) or ["empty"]:
            v[int(hashlib.md5(tok.encode()).hexdigest(), 16) % settings.EMBED_DIM] += 1.0
        n = math.sqrt(sum(x * x for x in v))
        return [x / n for x in v]


class FakeScorer:
    """Token-overlap P/R; `fixed` forces a score; `down` simulates an outage (case 17)."""

    def __init__(self, fixed: tuple[float, float] | None = None):
        self.fixed, self.down = fixed, False

    def score(self, candidate: str, reference: str) -> tuple[float, float]:
        if self.down:
            raise ConnectionError("BERTScore model unavailable")
        if self.fixed:
            return self.fixed
        c, r = set(tokens(candidate)), set(tokens(reference))
        common = len(c & r)
        return (common / len(c) if c else 0.0), (common / len(r) if r else 0.0)


class FakeLlm:
    """Replies with the next scripted dict, or with `reply(system, user)` if given."""

    def __init__(self, *replies: dict, reply=None):
        self.replies, self.reply, self.calls = list(replies), reply, []

    def complete_json(self, system: str, user: str) -> dict:
        self.calls.append((system, user))
        return self.reply(system, user) if self.reply else self.replies.pop(0)
