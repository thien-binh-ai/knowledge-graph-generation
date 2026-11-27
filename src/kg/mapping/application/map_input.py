import re

from kg.mapping.domain.mapping_request import MappingRequest
from kg.mapping.domain.ports import SignalExtractor
from kg.mapping.domain.repository import MappingUnitOfWork
from kg.semantic.ports import Embedder, cosine
from kg.harness.skills import split_command
from kg.shared import settings
from kg.shared.errors import NotFound, Rejected
from kg.shared.ids import new_id

POOL = 20  # roots fetched per signal before scoring; the request keeps the best k
_FACT_VECTORS: dict[tuple[str, str], list[float]] = {}  # (embedder, node facts text) → vector
_FACT_VECTORS_MAX = 20_000


def _embed_cached(embedder: Embedder, texts: list[str]) -> list[list[float]]:
    """Node fact texts repeat across requests; embedding them again cost ~3.5 s per request on CPU.
    Keyed by the text itself, so a node whose facts change is embedded again."""
    model = getattr(embedder, "model_name", "")
    found = {t: v for t in dict.fromkeys(texts) if (v := _FACT_VECTORS.get((model, t))) is not None}
    missing = [t for t in dict.fromkeys(texts) if t not in found]
    if missing:
        found.update(zip(missing, embedder.embed(missing)))
        if len(_FACT_VECTORS) + len(missing) > _FACT_VECTORS_MAX:
            _FACT_VECTORS.clear()  # shortcut: drop all when full, use an LRU if graphs outgrow 20k nodes
        _FACT_VECTORS.update({(model, t): found[t] for t in missing})
    return [found[t] for t in texts]  # from this call's copy: another worker thread may clear the cache meanwhile


def warm_up(graph, embedder: Embedder) -> int:
    """Embed every Active root's facts once, at worker start, so the first questions do not pay for it."""
    texts = [" ".join(n["facts"]) or n["name"] for n in graph.active_roots()]
    for i in range(0, len(texts), 64):
        _embed_cached(embedder, texts[i:i + 64])
    return len(texts)


def receive_input(uow: MappingUnitOfWork, input: str) -> MappingRequest:
    """C19, first half (API): store the request; the worker resolves it, so the API loads no model (D7)."""
    request = MappingRequest.receive(new_id(), input)
    with uow:
        uow.requests.save(request)
    return request


def _words(terms: list[str]) -> set[str]:
    return {w for t in terms for w in re.findall(r"\w+", t.lower())}


def _overlap(asked: list[str], have: list[str]) -> float:
    a = _words(asked)
    return len(a & _words(have)) / len(a) if a else 0.0


def map_input(uow: MappingUnitOfWork, graph, embedder: Embedder, extractor: SignalExtractor, request_id: str) -> None:
    """C19, second half (on MappingRequested). Ranks Active roots by four signals (A18 weights); embedder down →
    raises → the request stays Received and is retried."""
    with uow:
        request = uow.requests.get(request_id)
    if request is None:
        raise NotFound("request not found")
    if request.state != "Received":
        raise Rejected("already resolved")  # redelivery
    skill, text = split_command(request.input)  # "/query-reading ..." pins that skill (checked by the API)
    signals = extractor.extract(text, pinned=[skill] if skill else ())
    query = embedder.embed([text])[0]
    pool = {n["id"]: n for n in graph.nearest_active_roots(query, POOL)}
    pool.update({n["id"]: n for n in graph.keyword_match(signals["keywords"] + signals["invariants"], POOL)})
    nodes = list(pool.values())
    facts_query = embedder.embed([" ".join(signals["facts"])])[0] if signals["facts"] else None
    node_facts = _embed_cached(embedder, [" ".join(n["facts"]) or n["name"] for n in nodes]) if facts_query and nodes else []

    candidates = []
    for i, n in enumerate(nodes):
        scores = {"semantics": max(0.0, cosine(query, n["embedding"]))}
        if signals["keywords"]:
            scores["keywords"] = _overlap(signals["keywords"], n["keywords"] + [n["name"], *n["aliases"]])
        if facts_query:
            scores["facts"] = max(0.0, cosine(facts_query, node_facts[i]))
        if signals["invariants"]:
            scores["invariants"] = _overlap(signals["invariants"], n["invariants"] + n["keywords"])
        # signals the input does not carry are left out instead of counting as 0
        weight = sum(settings.MAP_WEIGHTS[s] for s in scores)
        score = sum(settings.MAP_WEIGHTS[s] * v for s, v in scores.items()) / weight
        candidates.append({"node_id": n["id"], "name": n["name"], "type": n["type"], "facts": n["facts"][:5],
                           "score": round(score, 4), "scores": {s: round(v, 4) for s, v in scores.items()}})
    with uow:
        request = uow.requests.get(request_id)
        request.resolve(signals, candidates)
        uow.requests.save(request)
