"""Global search: community detection, summaries that keep only supported findings, reuse, and ranking."""

from kg.api.chat import _seen_nodes, rank_communities
from kg.graph.application.build_communities import build_communities
from kg.graph.domain.communities import Community, detect
from kg.graph.infrastructure.community_summariser_llm import LlmCommunitySummariser
from kg.semantic.fakes import FakeLlm


def test_two_linked_cliques_become_two_communities_and_isolated_nodes_are_left_out():
    nodes = ["a1", "a2", "a3", "b1", "b2", "b3", "lone"]
    edges = [("a1", "a2"), ("a2", "a3"), ("a1", "a3"), ("b1", "b2"), ("b2", "b3"), ("b1", "b3"), ("a3", "b1")]
    assert detect(nodes, edges) == [["a1", "a2", "a3"], ["b1", "b2", "b3"]]


def test_detection_is_deterministic():
    nodes = [f"n{i}" for i in range(10)]
    edges = [(f"n{i}", f"n{i + 1}") for i in range(9)]
    assert detect(nodes, edges) == detect(list(reversed(nodes)), list(reversed(edges)))


def test_a_finding_that_cites_no_member_is_dropped():
    reply = {"title": "Scholarships", "summary": "s",
             "findings": [{"text": "GPA 3.2 needed", "nodes": ["Level A"]},
                          {"text": "invented", "nodes": ["Not a member"]}, {"text": "", "nodes": ["Level A"]}]}
    c = Community.summarised("c1", ["n1"], reply, {"Level A"})
    assert c.findings == [{"text": "GPA 3.2 needed", "nodes": ["Level A"]}]


class Store:
    def __init__(self, nodes, relations, existing=()):
        self.nodes, self.relations, self.kept, self.saved = nodes, relations, list(existing), None

    def snapshot(self):
        return self.nodes, self.relations

    def existing(self):
        return self.kept

    def replace(self, communities):
        self.saved = communities


NODES = [{"id": i, "name": f"N{i}", "type": "concept", "facts": [f"fact {i}"]} for i in ("1", "2", "3")]
RELS = [("1", "requires", "2"), ("2", "requires", "3")]


def reply(system, user):
    return {"title": "T", "summary": "S", "findings": [{"text": "fact 1", "nodes": ["N1"]}]}


def test_build_summarises_once_then_reuses_an_unchanged_community():
    llm = FakeLlm(reply=reply)
    first = Store(NODES, RELS)
    assert build_communities(first, LlmCommunitySummariser(llm)) == {"communities": 1, "reused": 0, "summarised": 1}
    assert "N1 --requires--> N2" in llm.calls[0][1]
    again = Store(NODES, RELS, first.saved)
    assert build_communities(again, LlmCommunitySummariser(llm))["reused"] == 1
    assert len(llm.calls) == 1 and again.saved[0]["title"] == "T"


def test_a_changed_fact_is_summarised_again():
    llm = FakeLlm(reply=reply)
    first = Store(NODES, RELS)
    build_communities(first, LlmCommunitySummariser(llm))
    changed = [{**NODES[0], "facts": ["new fact"]}, *NODES[1:]]
    build_communities(Store(changed, RELS, first.saved), LlmCommunitySummariser(llm))
    assert len(llm.calls) == 2


COMMUNITIES = [
    {"title": "Học bổng khuyến khích", "summary": "Điều kiện điểm", "findings": [{"text": "GPA", "nodes": ["HB"]}],
     "size": 3},
    {"title": "Thesis evaluation", "summary": "How a thesis is graded", "findings": [], "size": 9},
]


def test_ranking_prefers_shared_words_ignoring_accents():
    assert rank_communities(COMMUNITIES, "hoc bong la gi")[0]["title"] == "Học bổng khuyến khích"


def test_a_question_about_everything_gets_the_largest_first():
    assert rank_communities(COMMUNITIES, "overview?")[0]["title"] == "Thesis evaluation"


def test_nodes_a_global_finding_cites_count_as_returned():
    actions = [{"tool": "global_search", "result": {"communities": rank_communities(COMMUNITIES, "x")}}]
    assert _seen_nodes(actions) == {"HB"}
