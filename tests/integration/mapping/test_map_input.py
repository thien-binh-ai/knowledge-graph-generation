"""T15: Agent 3 through the worker handlers."""

from kg.graph.application.remove_provenance import remove_provenance
from kg.graph.infrastructure.sql_repositories import SqlGraphUnitOfWork
from kg.mapping.application.map_input import receive_input
from kg.mapping.infrastructure.sql_repository import SqlMappingUnitOfWork
from kg.semantic.fakes import FakeEmbedder
from tests.fakes import FakeExtractor, FakeJudge, Pipeline

TIMEOUT = "The login request timeout must be under 5 s."
QUERY = "the timeout of the login request must be under 5 s"


def build(p, *nodes):
    p.generator.nodes = list(nodes)
    p.upload(" ".join(n["facts"][0] for n in nodes).encode())
    p.run()


def n(key, name, fact, keywords=(), invariants=()):
    return {"key": key, "name": name, "type": "requirement", "facts": [fact], "keywords": list(keywords),
            "invariants": list(invariants)}


def map_(p, text):
    request = receive_input(SqlMappingUnitOfWork(p.db), text)
    p.run()
    with SqlMappingUnitOfWork(p.db) as uow:
        return uow.requests.get(request.id)


def test_maps_to_ranked_candidates_with_per_signal_scores(db):  # case 42
    p = Pipeline(db, judge=FakeJudge(False), extractor=FakeExtractor(
        {"facts": [QUERY], "keywords": ["login", "timeout"], "invariants": ["timeout"]}))
    build(p, n("t", "Login timeout", TIMEOUT, ["login", "timeout"], ["timeout"]),
          *[n(f"x{i}", f"Other {i}", f"Unrelated report number {i} is filed monthly.") for i in range(6)])
    r = map_(p, QUERY)
    assert r.state == "Mapped" and len(r.candidates) == 5
    best = r.candidates[0]
    assert best["name"] == "Login timeout" and best["score"] >= 0.75
    assert set(best["scores"]) == {"facts", "keywords", "semantics", "invariants"}


def test_weak_best_is_no_match_with_nearest_candidates(db):  # case 43
    p = Pipeline(db, judge=FakeJudge(False))
    build(p, n("t", "Login timeout", TIMEOUT))
    r = map_(p, "Monthly reports are filed by the finance team.")
    assert r.state == "NoMatch" and r.candidates and r.candidates[0]["score"] < 0.75


def test_merged_node_returns_its_root(db):  # case 44
    p = Pipeline(db, judge=FakeJudge(False))
    build(p, n("a", "Login timeout", TIMEOUT), n("b", "Auth limit", "Authentication limits are strict."))
    a, b = (str(p.one("select id from nodes where data ->> 'name' = :n", n=x)) for x in ("Login timeout", "Auth limit"))
    with SqlGraphUnitOfWork(db) as uow:
        na, nb = uow.nodes.get(a), uow.nodes.get(b)
        na.merge_into(nb)
        uow.nodes.save(na)
        uow.nodes.save(nb)
    r = map_(p, QUERY)
    ids = [c["node_id"] for c in r.candidates]
    assert a not in ids and ids[0] == b


def test_retired_node_never_returned(db):  # case 45
    p = Pipeline(db, judge=FakeJudge(False))
    build(p, n("a", "Login timeout", TIMEOUT))
    passages = p.one("select array_agg(p ->> 'passage_id') from nodes, "
                     "jsonb_array_elements(data -> 'facts') f, jsonb_array_elements(f -> 'provenance') p")
    remove_provenance(SqlGraphUnitOfWork(db), FakeEmbedder(), passages)
    assert p.one("select state from nodes") == "Retired"
    r = map_(p, TIMEOUT)
    assert r.state == "NoMatch" and r.candidates == []


def test_empty_graph_is_no_match_without_candidates(db):  # case 47
    p = Pipeline(db)
    r = map_(p, QUERY)
    assert (r.state, r.candidates) == ("NoMatch", [])


def test_node_fact_vectors_are_cached_and_follow_fact_changes():
    from kg.mapping.application import map_input as mi

    class Counting(FakeEmbedder):
        calls = 0

        def embed(self, texts):
            Counting.calls += len(texts)
            return super().embed(texts)

    mi._FACT_VECTORS.clear()
    e = Counting()
    first = mi._embed_cached(e, ["a b", "c d", "a b"])
    assert Counting.calls == 2 and first[0] == first[2]
    mi._embed_cached(e, ["a b", "c d"])
    assert Counting.calls == 2  # cached
    mi._embed_cached(e, ["a b changed"])
    assert Counting.calls == 3  # a node whose facts changed is embedded again


def test_warm_up_embeds_active_roots(db):
    from kg.graph.public import GraphQueries
    from kg.mapping.application import map_input as mi
    p = Pipeline(db, judge=FakeJudge(False))
    build(p, n("a", "Login timeout", TIMEOUT, ["timeout"]))
    mi._FACT_VECTORS.clear()
    assert mi.warm_up(GraphQueries(db), p.embedder) == 1 and len(mi._FACT_VECTORS) == 1
