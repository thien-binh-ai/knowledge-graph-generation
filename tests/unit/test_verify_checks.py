"""Verify: code checks only the shape and the quotes of the agent's tree, never the comparison."""

import pytest
from pydantic import ValidationError

from kg.api.chat import Reply, VerifyResult, quote_problems, verify_mismatch
from kg.api import verify as agent4

NODES = {"n1": ["Plan A | Score: high | Rating: good, top", "score >= 80"], "n2": ["units >= 15"]}
MESSAGE = "My score is 85 and my rating is good."


def tree(score="85", condition="score >= 80", node="n1", result="true"):
    return {"target_id": "n1", "result": result, "tree": {"op": "and", "result": result, "children": [
        {"node_id": node, "condition": condition, "var": "score", "user_value": score, "result": result},
        {"node_id": "n2", "condition": "units >= 15", "var": "units", "user_value": "", "result": "unknown"}]}}


def problems(data):
    return quote_problems(VerifyResult.model_validate(data), NODES.get, MESSAGE)


def test_exact_quotes_pass_and_an_empty_value_is_allowed():
    assert problems(tree()) == []


def test_an_invented_condition_or_value_or_node_is_reported():
    assert any("not a fact or invariant" in p for p in problems(tree(condition="score >= 70")))
    assert any("not in the user's message" in p for p in problems(tree(score="95")))
    assert any("no Active node" in p for p in problems(tree(node="n9")))


def test_results_must_be_three_valued():
    assert any("must be one of" in p for p in problems(tree(result="maybe")))


class Graph:
    """Two nodes: a target with a row and its own rule, and a parent with a general rule."""
    nodes = {"t": {"id": "t", "name": "Plan A", "type": "level", "aliases": [], "invariants": ["score >= 80"],
                   "facts": ["Plan A | Score: high | Rating: good, top"]},
             "p": {"id": "p", "name": "Plans", "type": "concept", "aliases": [], "invariants": ["units >= 15"],
                   "facts": ["Plans are given each term."]}}

    def get_root(self, i):
        return self.nodes.get(i)

    def relations_of(self, i):
        return [{"direction": "in", "type": "has-level", "node_id": "p", "name": "Plans"}] if i == "t" else []


class Llm:
    def __init__(self, *replies):
        self.replies, self.calls = list(replies), []

    def complete_json(self, system, user):
        self.calls.append(user)
        return self.replies.pop(0)


def test_conditions_number_the_target_and_its_parents_rules():
    numbered = agent4.conditions(Graph(), "t")
    assert [(c["n"], c["role"], c["text"]) for c in numbered] == [
        (1, "target", "score >= 80"), (2, "target", "Plan A | Score: high | Rating: good, top"),
        (3, "parent", "units >= 15")]


def test_a_compact_reply_becomes_a_tree_with_the_quoted_conditions():
    reply = {"r": "u", "tree": {"op": "and", "r": "u", "children": [
        {"c": 1, "var": "score", "v": "85", "r": "t"}, {"c": 3, "var": "units", "v": "", "r": "u"}]}}
    result = agent4.verify(Graph(), "t", MESSAGE, llm=Llm(reply))
    assert result.result == "unknown"
    assert [(leaf.condition, leaf.user_value, leaf.result) for leaf in result.tree.children] == [
        ("score >= 80", "85", "true"), ("units >= 15", "", "unknown")]


def test_an_invented_value_is_sent_back_once_with_the_problem():
    bad = {"r": "t", "tree": {"op": "and", "r": "t", "children": [{"c": 1, "var": "score", "v": "95", "r": "t"}]}}
    good = {"r": "t", "tree": {"op": "and", "r": "t", "children": [{"c": 1, "var": "score", "v": "85", "r": "t"}]}}
    llm = Llm(bad, good)
    result = agent4.verify(Graph(), "t", MESSAGE, llm=llm)
    assert len(llm.calls) == 2 and "not in the user's message" in llm.calls[1]
    assert result.tree.children[0].user_value == "85"


def test_a_reply_must_not_contradict_verify():
    unknown = [VerifyResult.model_validate(tree(result="unknown"))]
    decided = [VerifyResult.model_validate(tree())]
    assert verify_mismatch(Reply(status="answered", message="Yes."), unknown)
    assert not verify_mismatch(Reply(status="needs_info", message="Not yet."), unknown)
    assert verify_mismatch(Reply(status="needs_info", message="Not yet."), decided)
    assert not verify_mismatch(Reply(status="answered", message="Yes."), decided)
    assert not verify_mismatch(Reply(status="answered", message="Yes."), [])  # verify did not run


def test_verify_prompts_and_skills_name_nothing_from_the_sample_documents():
    import inspect
    from pathlib import Path

    from kg.api import chat
    from kg.harness.skills import SKILLS_ROOT

    texts = [chat.SYSTEM, chat.PICK, chat.GOAL, chat.REPLY, agent4.SYSTEM, inspect.getsource(chat.quote_problems),
             inspect.getsource(agent4.conditions),
             (Path(SKILLS_ROOT) / "verify/build-and-evaluate/SKILL.md").read_text(),
             (Path(SKILLS_ROOT) / "assistant/check-user-data/SKILL.md").read_text()]
    # terms of the sample documents; generic words ("grade", "level") describe the method and are allowed
    terms = ["học bổng", "hbht", "hbkkht", "hbts", "xuất sắc", "giỏi", "rèn luyện", "tín chỉ", "điểm",
             "scholarship", "719", "đhqt"]
    found = [(t, i) for i, s in enumerate(texts) for t in terms if t in s.lower()]
    assert found == []


def test_operator_and_result_case_does_not_matter():
    data = tree()
    data["tree"]["op"], data["result"] = "AND", "True"
    assert problems(data) == [] and VerifyResult.model_validate(data).tree.op == "and"


def test_the_picker_gets_short_ids_and_they_map_back_to_nodes(monkeypatch):
    from kg.api import chat

    options = [{"id": "uuid-a", "name": "Plan A", "aliases": []}, {"id": "uuid-b", "name": "Plan B", "aliases": []}]
    seen = []

    class Llm:
        def complete_json(self, system, user):
            seen.append(user)
            return {"user_data": True, "targets": ["n2", "n9"]}  # n9 is not listed: ignored

    monkeypatch.setattr(chat, "_options", lambda graph, cands: options)
    picked = chat._pick(Llm(), "my score is 85", [{"node_id": "x"}], graph=None)
    assert picked == ["uuid-b"] and "uuid-a" not in seen[0] and '"id": "n1"' in seen[0]


def test_digest_keeps_the_alternatives_that_matter_and_shares_common_missing_values():
    leaf = lambda c, r, v="": {"node_id": "t", "condition": c, "var": c.split()[0], "user_value": v, "result": r}  # noqa: E731
    tree = {"op": "and", "result": "unknown", "children": [
        {"op": "or", "result": "unknown", "children": [
            {"op": "and", "result": "false", "children": [leaf("score >= 90", "false", "85")]},
            {"op": "and", "result": "unknown", "children": [leaf("score >= 80", "true", "85"),
                                                            leaf("rating good", "unknown")]}]},
        leaf("units >= 15", "unknown")]}
    r = [VerifyResult.model_validate({"target_id": "t", "result": "unknown", "tree": tree}),
         VerifyResult.model_validate({"target_id": "t", "result": "unknown", "tree": {
             "op": "and", "result": "unknown", "children": [leaf("units >= 15", "unknown")]}})]
    d = agent4.digest(Graph(), r)
    first = d["targets"][0]
    assert [m["condition"] for m in first["met"]] == ["score >= 80"]
    assert first["not_met"] == []  # the failed alternative is left out: another way is still open
    assert [m["condition"] for m in first["missing"]] == ["rating good"]
    assert [m["condition"] for m in d["missing_for_all"]] == ["units >= 15"]  # said once


def _tree(*ways, common=()):
    leaf = lambda c, r, v="": {"node_id": "t", "condition": c, "var": c.split()[0], "user_value": v, "result": r}  # noqa: E731
    alt = [{"op": "and", "result": res, "children": [leaf(*x) for x in xs]} for res, xs in ways]
    root = {"op": "and", "result": "unknown", "children": [{"op": "or", "result": "unknown", "children": alt},
                                                            *(leaf(*x) for x in common)]}
    return VerifyResult.model_validate({"target_id": "t", "result": "unknown", "tree": root})


def test_the_checklist_is_the_closest_way_minus_what_is_met_plus_common_conditions():
    r = _tree(("false", [("score >= 90", "false", "85"), ("rating top", "unknown")]),
              ("unknown", [("score >= 80", "true", "85"), ("rating good", "unknown")]),
              common=[("units >= 15", "unknown"), ("no failed course", "true", "none failed")])
    assert [x.condition for x in agent4.checklist(r)] == ["rating good", "units >= 15"]


def test_checklist_items_keep_numbers_or_fall_back_to_the_condition():
    from kg.api.chat import checklist_items

    leaves = agent4.checklist(_tree(("unknown", [("units >= 15", "unknown")])))
    assert checklist_items(leaves, ["Take at least 15 units."]) == ["Take at least 15 units."]
    assert checklist_items(leaves, ["Take enough units."]) == ["units: units >= 15"]  # the number was lost
    assert checklist_items(leaves, ["a", "b"]) == ["units: units >= 15"]  # wrong count: the conditions decide

