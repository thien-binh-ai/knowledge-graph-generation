"""One ReAct turn: a turn that spends its tool budget still ends with a decision."""

from kg.construction.domain.edge_review import ReviewTools
from kg.construction.infrastructure import react
from kg.semantic.fakes import FakeLlm

PASSAGES = [{"id": "p0", "position": 0, "text": "Office X approves plan Y."}]


class Graph:
    def get_node(self, node_id):
        return {"id": node_id}

    def neighbors(self, node_id):
        return []


def tools(max_calls):
    return ReviewTools(PASSAGES, (0, 0), 5, lambda q, k: PASSAGES, Graph(), max_calls)


def search(q):
    return {"thought": "look", "action": {"tool": "search_passages", "args": {"query": q}}}


def test_a_turn_that_runs_out_of_tool_calls_is_asked_for_its_decision():
    decision = {"decision": "defend", "quote": "Office X approves plan Y", "passage": 0}
    llm = FakeLlm(search("a"), search("b"), {"thought": "decide", "final": decision})
    final, steps = react.turn(llm, "SYS", "Relation", tools(max_calls=1))
    assert final == decision and steps[-1]["forced"] is True
    assert "tools are closed" in llm.calls[-1][1]


def test_a_turn_that_answers_on_its_own_is_not_asked_again():
    decision = {"decision": "withdraw", "quote": "x", "passage": 0}
    llm = FakeLlm({"thought": "done", "final": decision})
    assert react.turn(llm, "SYS", "Relation", tools(max_calls=6)) == (decision, [{"thought": "done", "final": decision}])
    assert len(llm.calls) == 1
