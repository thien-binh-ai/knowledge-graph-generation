"""Token usage of LLM calls: one row per call in llm_usage, summed for the admin token meter.

Recording is off until `configure(engine)` is called (the API and the worker do it), so unit tests and scripts
never write. A failed write is logged and dropped: usage tracking must never fail the call it measures.
"""

import logging

from sqlalchemy import Engine, text

from kg.shared import settings

log = logging.getLogger("kg.usage")
_engine: Engine | None = None

# USD per 1M tokens: input, output, cache read, cache write (5-minute TTL = 1.25 x input).
# Public first-party prices; a gateway (ANTHROPIC_BASE_URL) may bill differently, so the cost is an estimate.
PRICES: dict[str, tuple[float, float, float, float]] = {
    "claude-opus-5-5": (4.0, 20.0, 0.20, 5.0),
    "claude-opus-5": (5.0, 25.0, 0.50, 6.25),
    "claude-opus-4": (5.0, 25.0, 0.50, 6.25),
    "claude-sonnet-5-5": (2.0, 10.0, 0.10, 2.5),
    "claude-sonnet-5": (2.0, 10.0, 0.20, 2.5),
    "claude-sonnet-4": (3.0, 15.0, 0.30, 3.75),
    "claude-haiku-5-5": (0.10, 0.50, 0.01, 0.125),
    "claude-haiku-4": (1.0, 5.0, 0.10, 1.25),
    "claude-3-5-haiku": (0.80, 4.0, 0.08, 1.0),
}


def price_of(model: str) -> tuple[float, float, float, float] | None:
    """Prices of the longest matching model prefix; `claude-opus-5.5` and dated ids match too. None: unknown."""
    prices = {**PRICES, **settings.MODEL_PRICES}  # KG_MODEL_PRICES adds or overrides entries
    name = model.lower().replace(".", "-")
    hits = [k for k in prices if name == k or name.startswith(k + "-")]
    return prices[max(hits, key=len)] if hits else None


def cost_usd(model: str, input_tokens: int, output_tokens: int, cache_read: int, cache_write: int) -> float | None:
    p = price_of(model)
    if p is None:
        return None
    return (input_tokens * p[0] + output_tokens * p[1] + cache_read * p[2] + cache_write * p[3]) / 1_000_000


def configure(engine: Engine | None) -> None:
    global _engine
    _engine = engine


def record(agent: str, model: str, input_tokens: int = 0, output_tokens: int = 0, cache_read: int = 0,
           cache_write: int = 0) -> None:
    if _engine is None or not (input_tokens or output_tokens or cache_read or cache_write):
        return
    try:
        with _engine.begin() as conn:
            conn.execute(text(
                "insert into llm_usage (agent, model, input_tokens, output_tokens, cache_read, cache_write) "
                "values (:a, :m, :i, :o, :r, :w)"),
                {"a": agent, "m": model, "i": input_tokens, "o": output_tokens, "r": cache_read, "w": cache_write})
    except Exception:  # noqa: BLE001 - see the module docstring
        log.warning("could not record token usage", exc_info=True)


def record_anthropic(agent: str, model: str, usage) -> None:
    """From an Anthropic SDK `response.usage`."""
    if usage is None:
        return
    record(agent, model, getattr(usage, "input_tokens", 0) or 0, getattr(usage, "output_tokens", 0) or 0,
           getattr(usage, "cache_read_input_tokens", 0) or 0, getattr(usage, "cache_creation_input_tokens", 0) or 0)


def summary(engine: Engine, hours: float) -> dict:
    """Totals and per-agent rows for the last `hours`."""
    with engine.connect() as conn:
        rows = conn.execute(text(
            "select agent, model, sum(input_tokens) i, sum(output_tokens) o, sum(cache_read) r, sum(cache_write) w, "
            "count(*) n from llm_usage where at >= now() - make_interval(secs => :s) group by agent, model"),
            {"s": hours * 3600}).all()
    agents: dict[str, dict] = {}
    total = {"input_tokens": 0, "output_tokens": 0, "cache_read": 0, "cache_write": 0, "calls": 0, "cost_usd": 0.0,
             "unpriced_tokens": 0}
    for r in rows:
        i, o, cr, cw = int(r.i), int(r.o), int(r.r), int(r.w)
        cost = cost_usd(r.model, i, o, cr, cw)
        a = agents.setdefault(r.agent, {"agent": r.agent, "models": [], "input_tokens": 0, "output_tokens": 0,
                                        "cache_read": 0, "cache_write": 0, "calls": 0, "cost_usd": 0.0})
        a["models"].append(r.model)
        for row in (a, total):
            row["input_tokens"] += i
            row["output_tokens"] += o
            row["cache_read"] += cr
            row["cache_write"] += cw
            row["calls"] += int(r.n)
            row["cost_usd"] += cost or 0.0
        if cost is None:
            total["unpriced_tokens"] += i + o + cr + cw
    by_agent = sorted(agents.values(), key=lambda a: -(a["input_tokens"] + a["output_tokens"] + a["cache_read"]
                                                       + a["cache_write"]))
    return {"hours": hours, "total": total, "by_agent": by_agent}
