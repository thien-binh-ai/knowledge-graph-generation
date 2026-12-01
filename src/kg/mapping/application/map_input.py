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
BACKFILL_BATCH = 64


def _facts_vectors(embedder: Embedder, nodes: list[dict]) -> list[list[float]]:
    """Each node's stored facts vector (written on commit). A node committed before vectors were stored is
    embedded here, for this request only; the worker's backfill stores it for later ones. Memory per request is
    the pool, never the graph."""
    missing = [i for i, n in enumerate(nodes) if n.get("facts_embedding") is None]
    fresh = embedder.embed([" ".join(nodes[i]["facts"]) or nodes[i]["name"] for i in missing]) if missing else []
    vectors = [n.get("facts_embedding") for n in nodes]
    for i, v in zip(missing, fresh):
        vectors[i] = v
    return vectors


def warm_up(graph, embedder: Embedder) -> int:
    """Store the facts vector of every Active root that has none, batch by batch (worker start). Reads one batch
    at a time, so it holds a batch in memory whatever the size of the graph; afterwards new commits store theirs."""
    done = 0
    while batch := graph.missing_facts_vectors(BACKFILL_BATCH):
        graph.store_facts_vectors(dict(zip([n["id"] for n in batch], embedder.embed([n["text"] for n in batch]))))
        done += len(batch)
    return done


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
    node_facts = _facts_vectors(embedder, nodes) if facts_query and nodes else []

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
