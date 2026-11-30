"""§5.6 / §7.6 KnowledgeNode (T8, T9, T13), union-find (case 30), §5.7 / §7.7 Relation (T11, T13)."""

import pytest

from kg.graph.domain.knowledge_node import KnowledgeNode, facts_from
from kg.graph.domain.relation import Relation
from kg.graph.domain.union_find import find
from kg.shared.errors import Rejected

FACTS = facts_from(["Sessions expire daily."], "doc1", 1, ["p1"])


def node(state: str = "Active", id: str = "n1", facts=FACTS) -> KnowledgeNode:
    n = KnowledgeNode.create(id, "d1", "Session", "concept", facts, ["session"], [], "agent")
    if state == "Merged":
        n.merge_into(KnowledgeNode.create("root", "d0", "Root", "concept", FACTS, [], [], "agent"))
    if state == "Retired":
        n.remove_provenance({"p1"})
    n.events.clear()
    return n


# T8
def test_create_needs_a_fact_with_provenance():
    with pytest.raises(Rejected):
        KnowledgeNode.create("n1", "d1", "X", "t", [], [], [], "agent")
    with pytest.raises(Rejected):
        KnowledgeNode.create("n1", "d1", "X", "t", [{"text": "f", "provenance": []}], [], [], "agent")


def test_each_fact_carries_its_provenance():  # A11
    n = node()
    assert n.facts == [{"text": "Sessions expire daily.",
                        "provenance": [{"document_id": "doc1", "version": 1, "passage_id": "p1"}]}]


# §7.6 Absorb column
def test_absorb_active_stays_active():
    n = node()
    n.absorb("d2", "User session", facts_from(["A session holds a token."], "doc2", 1, ["p9"]), ["token"], [], "agent")
    assert n.state == "Active" and len(n.facts) == 2 and n.aliases == ["User session"]
    assert n.events[0].name == "FactsAbsorbed"


def test_absorb_retired_revives():  # case 29, A10
    n = node("Retired")
    n.absorb("d2", "Session", FACTS, [], [], "agent")
    assert n.state == "Active" and n.events[0].name == "NodeRevived"


def test_absorb_merged_rejected():
    with pytest.raises(Rejected, match="root"):
        node("Merged").absorb("d2", "x", FACTS, [], [], "agent")


def test_human_fact_taints_verification():  # A16: excluded from the regression sample
    n = node()
    n.absorb("d2", "x", FACTS, [], [], "human")
    assert n.verification == "human"


# §7.6 Merge column; Merged holds no facts
def test_merge_moves_facts_to_root():
    root = KnowledgeNode.create("root", "d0", "Root", "concept", facts_from(["r"], "doc", 1, ["p0"]), [], [], "agent")
    n = node()
    n.merge_into(root)
    assert (n.state, n.merged_into, n.facts) == ("Merged", "root", [])
    assert len(root.facts) == 2 and "Session" in root.aliases
    assert n.events[0].name == "NodesMerged"


@pytest.mark.parametrize("state", ["Merged", "Retired"])
def test_merge_rejected_unless_active(state):
    with pytest.raises(Rejected):
        node(state).merge_into(node(id="other"))


@pytest.mark.parametrize("state", ["Active", "Merged", "Retired"])
def test_split_never_supported(state):  # A8
    with pytest.raises(Rejected, match="not supported"):
        node(state).split()


# §7.6 Remove provenance column
def test_remove_some_provenance_stays_active():  # case 10 (domain part)
    n = node(facts=FACTS + facts_from(["Other doc fact."], "doc2", 1, ["q1"]))
    n.remove_provenance({"p1"})
    assert n.state == "Active" and [f["text"] for f in n.facts] == ["Other doc fact."]


def test_remove_last_provenance_retires():  # case 9 (domain part)
    n = node()
    n.remove_provenance({"p1"})
    assert n.state == "Retired" and [e.name for e in n.events] == ["ProvenanceRemoved", "NodeRetired"]


@pytest.mark.parametrize("state", ["Merged", "Retired"])
def test_remove_provenance_rejected(state):
    with pytest.raises(Rejected):
        node(state).remove_provenance({"p1"})


# union-find (case 30)
def test_find_walks_to_root_and_returns_path():
    parents = {"a": "b", "b": "c", "c": None}
    assert find("a", parents.get) == ("c", ["a", "b"])
    assert find("c", parents.get) == ("c", [])


# §7.7 Relation
PROV = [{"document_id": "doc1", "version": 1, "passage_id": "p1", "edge_draft_id": "e1"}]


def rel(state: str = "Active") -> Relation:
    r = Relation.link("r1", "a", "Uses", "b", PROV)
    if state == "Retired":
        r.endpoint_retired()
    r.events.clear()
    return r


def test_link_new_triple():  # case 31 (domain part)
    r = Relation.link("r1", "a", "Uses", "b", PROV)
    assert (r.type, r.state, r.events[0].name) == ("uses", "Active", "RelationLinked")


def test_link_self_loop_rejected():
    with pytest.raises(Rejected, match="self-loop"):
        Relation.link("r1", "a", "uses", "a", PROV)


def test_same_triple_adds_provenance():  # case 34 (domain part)
    r = rel()
    r.add_provenance([{**PROV[0], "document_id": "doc2", "passage_id": "q1"}])
    assert len(r.provenance) == 2 and r.events[0].name == "RelationProvenanceAdded"


def test_same_triple_relinks_retired():
    r = rel("Retired")
    r.add_provenance(PROV)
    assert r.state == "Active" and r.events[0].name == "RelationLinked"


def test_remove_provenance_retires_when_last():
    r = rel()
    r.remove_provenance({"p1"})
    assert r.state == "Retired"


def test_endpoints_merged_into_one_retires():  # case 35 (domain part)
    r = rel()
    r.endpoints_merged("b", "b")
    assert r.state == "Retired" and r.events[0].data["reason"] == "self-loop after merge"


def test_endpoints_merged_rewrites_ends():
    r = rel()
    r.endpoints_merged("root", "b")
    assert (r.source, r.state) == ("root", "Active")


@pytest.mark.parametrize("command", [lambda r: r.remove_provenance({"p1"}), lambda r: r.endpoint_retired(),
                                     lambda r: r.endpoints_merged("b", "b")])
def test_retired_relation_rejects(command):
    with pytest.raises(Rejected):
        command(rel("Retired"))

