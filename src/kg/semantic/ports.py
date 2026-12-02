import math
from typing import Protocol


class Embedder(Protocol):
    model_name: str

    def embed(self, texts: list[str]) -> list[list[float]]:
        """Unit-length vectors of settings.EMBED_DIM."""


class Ocr(Protocol):
    def page_text(self, pdf: bytes, page: int) -> str:
        """The text of one scanned page (1-based), tables one row per line as intake writes them."""


class BertScorer(Protocol):
    def score(self, candidate: str, reference: str) -> tuple[float, float]:
        """Raw (not baseline-rescaled) BERTScore precision and recall (A12)."""


class LlmGateway(Protocol):
    def complete_json(self, system: str, user: str) -> dict:
        """One chat completion whose reply is a JSON object."""


def cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    norm = math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(y * y for y in b))
    return dot / norm if norm else 0.0
