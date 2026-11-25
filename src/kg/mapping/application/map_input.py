import re

from kg.mapping.domain.mapping_request import MappingRequest
from kg.mapping.domain.ports import SignalExtractor
from kg.mapping.domain.repository import MappingUnitOfWork
from kg.semantic.ports import Embedder, cosine
from kg.shared import settings
from kg.shared.errors import NotFound, Rejected
from kg.shared.ids import new_id

POOL = 20  # roots fetched per signal before scoring; the request keeps the best k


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
    signals = extractor.extract(request.input)
    query = embedder.embed([request.input])[0]
    pool = {n["id"]: n for n in graph.nearest_active_roots(query, POOL)}
    pool.update({n["id"]: n for n in graph.keyword_match(signals["keywords"] + signals["invariants"], POOL)})
    nodes = list(pool.values())
    facts_query = embedder.embed([" ".join(signals["facts"])])[0] if signals["facts"] else None
    node_facts = embedder.embed([" ".join(n["facts"]) or n["name"] for n in nodes]) if facts_query and nodes else []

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
