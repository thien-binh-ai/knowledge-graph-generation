"""Communities against Postgres: built from committed nodes and relations, stored, read back, rebuilt in place."""

from kg.graph.application.commit_node import commit_node
from kg.graph.application.link_relation import link_relation
from kg.graph.infrastructure.sql_repositories import SqlGraphUnitOfWork
from kg.graph.public import CommunityQueries, build_communities
from kg.semantic.fakes import FakeEmbedder, FakeLlm
from kg.shared.ids import new_id
from tests.fakes import FakeJudge

DOC = "01900000-0000-7000-8000-0000000000d1"


def node(db, name, fact):
    event = {"draft_id": new_id(), "batch_id": new_id(), "document_id": DOC, "version": 1, "verification": "agent",
             "passage_ids": [new_id()], "name": name, "type": "concept", "facts": [fact], "keywords": [],
             "invariants": []}
    return commit_node(SqlGraphUnitOfWork(db, "fake-bow"), FakeEmbedder(), FakeJudge(), event)


def link(db, source, target):
    link_relation(SqlGraphUnitOfWork(db, "fake-bow"), {
        "edge_id": new_id(), "source_node": source, "type": "requires", "target_node": target,
        "document_id": DOC, "version": 1, "passage_ids": [new_id()]})


def test_communities_are_stored_and_a_rebuild_reuses_them(db):
    a = node(db, "Scholarship", "A scholarship is granted each semester.")
    b = node(db, "Minimum GPA", "The GPA must be at least 3.2 out of 4.")
    node(db, "Library hours", "The library opens at 7 am.")
    link(db, a, b)
    llm = FakeLlm(reply=lambda s, u: {"title": "Scholarship rules", "summary": "Who gets one.",
                                      "findings": [{"text": "GPA at least 3.2", "nodes": ["Minimum GPA"]}]})
    assert build_communities(db, llm)["summarised"] == 1
    [c] = CommunityQueries(db).all()
    assert c["title"] == "Scholarship rules" and c["size"] == 2 and sorted(c["node_ids"]) == sorted([a, b])
    assert build_communities(db, llm) == {"communities": 1, "reused": 1, "summarised": 0}
    assert len(llm.calls) == 1 and len(CommunityQueries(db).all()) == 1
