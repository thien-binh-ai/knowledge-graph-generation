from dataclasses import dataclass

from kg.shared import settings

UNSUPPORTED, LOW_PRECISION, LOW_RECALL, CONTRADICTION = "unsupported", "low precision", "low recall", "contradiction"


@dataclass(frozen=True)
class Span:
    """The 1–3 sentence window Agent 2 retrieved itself (A3)."""

    passage_ids: tuple[str, ...]
    text: str


@dataclass(frozen=True)
class Verification:
    """What Agent 2 found for one attempt; the aggregate turns it into a verdict."""

    span: Span | None
    p: float | None = None
    r: float | None = None
    contradiction: str | None = None  # LLM critique; vetoes a passing score (A2)


def critique_for(facts: list[str], v: Verification) -> dict | None:
    """The acceptance rule (A2, §5.3). None = accepted, else {"kind", "detail"}."""
    if not facts or v.span is None:
        return {"kind": UNSUPPORTED, "detail": "no supporting passage in this document version"}
    if v.contradiction:
        return {"kind": CONTRADICTION, "detail": v.contradiction}
    if v.p < settings.BERT_MIN_P:
        return {"kind": LOW_PRECISION, "detail": f"P={v.p:.2f}: content not in the span"}
    if v.r < settings.BERT_MIN_R:
        return {"kind": LOW_RECALL, "detail": f"R={v.r:.2f}: the span says more than the draft"}
    return None
