"""The merge judge keeps one reason per candidate, so a merge (or its absence) can be explained later."""

from kg.graph.domain.knowledge_node import KnowledgeNode
from kg.graph.infrastructure.same_node_judge_llm import _SYSTEM, LlmSameNodeJudge
from kg.semantic.fakes import FakeLlm


def node(i, name):
    return KnowledgeNode(f"n{i}", "Active", name, "level", [{"text": f"{name} fact", "provenance": [{}]}])


def test_reasons_are_kept_per_candidate():
    judge = LlmSameNodeJudge(FakeLlm({"why": ["same level of one scale", "other quantity"], "same": [True, False]}))
    assert judge.matches({"name": "Level L (Q)"}, [node(1, "L"), node(2, "L (R)")]) == [True, False]
    assert judge.last_reasons == ["same level of one scale", "other quantity"]


def test_a_reply_without_matching_reasons_keeps_none():
    judge = LlmSameNodeJudge(FakeLlm({"same": [True]}))
    assert judge.matches({"name": "A"}, [node(1, "A")]) == [True] and judge.last_reasons == []


def test_the_rule_covers_every_level_of_a_scale():
    assert "Decide every level of one scale the same way" in _SYSTEM
