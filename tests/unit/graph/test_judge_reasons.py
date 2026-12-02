"""The merge judge: a same-name candidate is judged alone, the rest together; one reason per candidate."""

import json

from kg.graph.domain.knowledge_node import KnowledgeNode
from kg.graph.infrastructure.same_node_judge_llm import _SYSTEM, LlmSameNodeJudge
from kg.semantic.fakes import FakeLlm


def node(i, name):
    return KnowledgeNode(f"n{i}", "Active", name, "level", [{"text": f"{name} fact", "provenance": [{}]}])


def by_entry(answers):
    """A judge model that answers every entry it is shown from {entry name: (same, why)}."""
    def reply(system, user):
        shown = [json.loads(block.split(":\n", 1)[1])["name"] for block in user.split("\n\n") if block.startswith("B")]
        return {"why": [answers[n][1] for n in shown], "same": [answers[n][0] for n in shown]}
    return FakeLlm(reply=reply)


ANSWERS = {"Level 2 (Q)": (True, "same level"), "Level 3 (Q)": (False, "other level"), "Plan Z": (False, "other thing")}


def test_a_same_name_candidate_is_judged_alone_and_the_rest_together():
    llm = by_entry(ANSWERS)
    judge = LlmSameNodeJudge(llm)
    nodes = [node(1, "Level 3 (Q)"), node(2, "Level 2 (Q)"), node(3, "Plan Z")]
    verdicts, reasons = judge.decide({"name": "Level 2 (R)"}, nodes)
    assert verdicts == [False, True, False] and reasons == ["other level", "same level", "other thing"]
    shown = sorted(user.count('"name"') - 1 for _, user in llm.calls)  # entries per call, A not counted
    assert shown == [1, 2]  # Level 2 alone; Level 3 and Plan Z together


def test_matches_returns_the_verdicts_only():
    judge = LlmSameNodeJudge(by_entry(ANSWERS))
    assert judge.matches({"name": "Level 2 (R)"}, [node(2, "Level 2 (Q)")]) == [True]


def test_a_reply_without_reasons_gives_empty_ones():
    judge = LlmSameNodeJudge(FakeLlm({"same": [True]}))
    assert judge.decide({"name": "Plan A (2024)"}, [node(1, "Plan A")]) == ([True], [""])


def test_the_very_same_name_is_merged_without_a_call():
    llm = FakeLlm()  # any call would fail: it has no reply queued
    nodes = [node(1, "Level 2 (Q)"), node(2, "Level 3 (Q)")]
    verdicts, reasons = LlmSameNodeJudge(llm).decide({"name": "level  2 (q)"}, nodes)
    assert verdicts == [True, False] and reasons[0] == "the same name" and llm.calls == []


def test_a_name_that_differs_in_its_qualifier_is_still_judged():
    llm = by_entry({"Level 2 (Q)": (False, "other quantity")})
    assert LlmSameNodeJudge(llm).decide({"name": "Level 2 (R)"}, [node(2, "Level 2 (Q)")])[0] == [False]
    assert len(llm.calls) == 1


def test_the_rule_covers_every_level_of_a_scale_and_the_documents_abbreviations():
    assert "Decide every level of one scale the same way" in _SYSTEM
    assert "abbreviation as the document defines it" in _SYSTEM


def test_table_lead_ins_reach_the_judge_with_each_entry():
    from kg.shared.table_context import TABLES
    llm = by_entry({"Level 2 (Q)": (False, "other quantity")})
    LlmSameNodeJudge(llm).decide({"name": "Level 2 (R)"}, [node(2, "Level 2 (Q)")],
                                 {TABLES: {"A": ["Terms are ranked by average:"], "n2": ["Items are rated:"]}})
    user = llm.calls[0][1]
    assert "Terms are ranked by average:" in user and "Items are rated:" in user and "\\u0000" not in user
