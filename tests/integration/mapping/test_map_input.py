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


class Counting(FakeEmbedder):
    def __init__(self):
        self.texts: list[str] = []

    def embed(self, texts):
        self.texts += texts
        return super().embed(texts)


def test_commit_stores_the_facts_vector(db):
    p = Pipeline(db, judge=FakeJudge(False))
    build(p, n("a", "Login timeout", TIMEOUT))
    assert p.one("select count(*) from nodes where state = 'Active' and facts_embedding is not null") == 1


def test_mapping_reads_stored_facts_vectors_instead_of_embedding_nodes(db):
    from kg.graph.public import GraphQueries
    from kg.mapping.application.map_input import map_input
    p = Pipeline(db, judge=FakeJudge(False), extractor=FakeExtractor(
        {"facts": [QUERY], "keywords": ["login"], "invariants": []}))
    build(p, n("a", "Login timeout", TIMEOUT, ["login"]))
    request = receive_input(SqlMappingUnitOfWork(db), QUERY)
    e = Counting()
    map_input(SqlMappingUnitOfWork(db), GraphQueries(db), e, p.extractor, request.id)
    assert TIMEOUT not in e.texts  # only the query and its facts are embedded, not the node's facts
    with SqlMappingUnitOfWork(db) as uow:
        assert uow.requests.get(request.id).candidates[0]["scores"]["facts"] > 0


def test_warm_up_backfills_only_nodes_without_a_vector(db):
    from kg.graph.public import GraphQueries
    from kg.mapping.application import map_input as mi
    p = Pipeline(db, judge=FakeJudge(False))
    build(p, n("a", "Login timeout", TIMEOUT), n("b", "Auth limit", "Authentication limits are strict."))
    from sqlalchemy import text
    with db.begin() as conn:  # as if committed before vectors were stored
        conn.execute(text("update nodes set facts_embedding = null where data ->> 'name' = 'Login timeout'"))
    e = Counting()
    assert mi.warm_up(GraphQueries(db), e) == 1 and e.texts == [TIMEOUT]
    assert p.one("select count(*) from nodes where facts_embedding is null") == 0
    assert mi.warm_up(GraphQueries(db), e) == 0  # nothing left: a restart embeds nothing
