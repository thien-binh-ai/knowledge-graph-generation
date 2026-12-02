"""Phase 5: the review debate with scripted agents. Generic text only."""

import pytest

from kg.construction.domain.edge_draft import EdgeDraft, endpoint
from kg.construction.domain.edge_review import ReviewTools, review
from kg.shared.errors import Rejected

PASSAGES = [{"id": f"p{i}", "position": i, "text": t} for i, t in enumerate([
    "Office X approves plan Y.",          # 0
    "Plan Y is filed with office X.",     # 1
    "Filler.",                            # 2
    "Office X does not approve plan Y.",  # 3, outside the window below
])]
REL = {"id": "e1", "source": "Office X", "type": "approves", "target": "Plan Y", "passage": 0}


class Graph:
    def get_node(self, node_id):
        return {"id": node_id}

    def neighbors(self, node_id):
        return []


def tools(max_calls=6, window=(0, 2)):
    def search(query, k):  # word overlap ranking over the whole document
        q = set(query.lower().split())
        return sorted(PASSAGES, key=lambda p: -len(q & set(p["text"].lower().rstrip(".").split())))[:k]
    return ReviewTools(PASSAGES, window, 5, search, Graph(), max_calls)


class Agent:
    """Each turn: call the listed tools, then return the move."""

    def __init__(self, *turns):
        self.turns = list(turns)

    def debate_turn(self, relation, history, t):
        calls, move = self.turns.pop(0)
        steps = [{"action": c, "observation": t.call(*c)} for c in calls]
        return (None if t.turn_over else move), steps


def run(gen, critic, first=None, read=(0,), rounds=3, t=None):
    first = first or {"verdict": "reject", "quote": "", "passage": None}
    return review(REL, first, set(read), gen, critic, t or tools(), rounds, lambda pos: {"passage_ids": [f"p{pos}"]})


READ1 = ("read_passages", {"passage": 1, "before": 0, "after": 0})
ACCEPT1 = {"verdict": "accept", "quote": "Plan Y is filed with office X", "passage": 1}


def test_defend_on_an_unread_quote_and_critic_accepts():
    gen = Agent(([READ1], {"decision": "defend", "quote": "Plan Y is filed with office X", "passage": 1}))
    outcome, history = run(gen, Agent(([READ1], ACCEPT1)))
    assert outcome["result"] == "accept" and outcome["span"] == {"passage_ids": ["p1"]}
    assert [h["actor"] for h in history] == ["critic", "generator", "critic"]


def test_defend_on_a_quote_the_critic_has_read_needs_review():
    gen = Agent(([("read_page", {"page": 0})], {"decision": "defend", "quote": "Office X approves plan Y", "passage": 0}))
    outcome, _ = run(gen, Agent())
    assert outcome == {"result": "needs_review", "reason": "defended without a quote the critic has not read"}


def test_withdraw_needs_a_quote_from_a_passage_read():
    gen = Agent(([], {"decision": "withdraw", "quote": "Plan Y is filed with office X", "passage": 1}))
    assert run(gen, Agent())[0]["result"] == "needs_review"
    gen = Agent(([READ1], {"decision": "withdraw", "quote": "Plan Y is filed with office X", "passage": 1}))
    assert run(gen, Agent())[0]["result"] == "drop"


def test_critic_does_not_flip_to_accept_on_a_passage_it_had_read():
    gen = Agent(([READ1], {"decision": "defend", "quote": "Plan Y is filed with office X", "passage": 1}),
                ([READ1], {"decision": "defend", "quote": "Plan Y is filed with office X", "passage": 1}))
    critic = Agent(([READ1], {"verdict": "reject", "passage": 1}), ([], {"verdict": "accept", **ACCEPT1}))
    outcome, _ = run(gen, critic, rounds=2)
    assert outcome["result"] == "needs_review"  # passage 1 was read in round 1, and round 2 brought nothing new


def test_revised_relation_may_be_accepted_on_known_evidence():
    gen = Agent(([], {"decision": "revise", "type": "files", "reverse": True}))
    critic = Agent(([READ1], ACCEPT1))
    outcome, _ = run(gen, critic, read=(0, 1))
    assert outcome["result"] == "accept" and outcome["type"] == "files" and outcome["reversed"] is True


def test_all_rounds_used_needs_review():
    gen = Agent(*[([], {"decision": "revise", "type": f"t{i}"}) for i in range(3)])
    critic = Agent(*[([], {"verdict": "reject"}) for _ in range(3)])
    assert run(gen, critic)[0] == {"result": "needs_review", "reason": "3 review rounds used"}


def test_tools_stay_inside_the_window():
    t = tools()
    assert "error" in t.call("read_passages", {"passage": 3, "before": 0, "after": 0})
    assert [p["passage"] for p in t.call("search_passages", {"query": "office x does not approve"})] == [0, 1, 2]


def test_widen_search_only_after_an_empty_search_and_once():
    t = tools(window=(2, 2))
    assert "error" in t.call("widen_search", {"query": "approve"})
    t.call("search_passages", {"query": "zzz"})  # the window holds only the filler: the search finds it
    t2 = ReviewTools(PASSAGES, (2, 2), 5, lambda q, k: [PASSAGES[3]], Graph(), 6)
    assert "error" in t2.call("search_passages", {"query": "approve"})
    assert [p["passage"] for p in t2.call("widen_search", {"query": "approve"})] == [3]
    assert "error" in t2.call("widen_search", {"query": "approve plan"})
    assert t2.log == [{"widen_search": "approve", "found": [3]}]


def test_repeated_call_ends_the_turn_and_calls_are_capped():
    t = tools(max_calls=2)
    t.call("read_page", {"page": 0})
    t.call("read_page", {"page": 0})
    assert t.turn_over
    t.start_turn()
    t.call("read_page", {"page": 0})  # cached across turns, allowed once per turn
    t.call("read_passages", {"passage": 1})
    assert not t.turn_over
    assert "at most 2" in t.call("get_node", {"node_id": "n"})["error"] and t.turn_over


def flagged() -> EdgeDraft:
    e = EdgeDraft.propose("e1", "b1", "d1", 1, endpoint(node_id="a"), endpoint(node_id="b"), "approves")
    e.flag(1, ["critic rejected"])
    e.events.clear()
    return e


def test_review_outcomes_on_the_edge():
    e = flagged()
    e.record_review(1, {"result": "accept", "type": "files", "reversed": True, "span": {"passage_ids": ["p1"]}},
                    review=[{"actor": "critic"}])
    assert (e.state, e.type, e.source["node_id"]) == ("Accepted", "files", "b")
    assert e.attempts[-1]["review"] == [{"actor": "critic"}]
    e = flagged()
    e.record_review(1, {"result": "needs_review", "reason": "3 review rounds used"})
    assert e.state == "NeedsReview" and e.events[-1].name == "EdgeDraftNeedsReview"
    with pytest.raises(Rejected):
        e.record_review(1, {"result": "accept"})


def test_structural_reject_goes_back_once_then_drops():
    e = EdgeDraft.propose("e1", "b1", "d1", 1, endpoint(node_id="a"), endpoint(node_id="b"), "approves")
    e.reject_structure(1, "the quote is not in passage [0]", True)
    assert e.state == "Rejected"
    e.revise("approves", quote="Office X approves plan Y", passage_id="p0")
    e.reject_structure(2, "the quote is not in passage [0]", True)
    assert e.state == "Dropped"


def test_a_person_approves_a_relation_that_needs_review():
    e = flagged()
    e.record_review(1, {"result": "needs_review", "reason": "3 review rounds used"})
    e.events.clear()
    e.approve("ann", {"passage_ids": ["p0"], "text": "Office X approves plan Y."})
    assert e.state == "Accepted" and e.events[-1].name == "EdgeDraftAccepted"
    assert e.attempts[-1]["reviewer"] == "ann"
    with pytest.raises(Rejected):
        e.approve("ann", {"passage_ids": ["p0"]})  # already accepted
    with pytest.raises(Rejected):
        flagged().approve("ann", {"passage_ids": ["p0"]})  # still in review, not undecided


TABLE = [{"id": f"t{i}", "position": i, "text": t} for i, t in enumerate([
    "Plan levels:",                              # 0, the heading that names the table
    "Level 2 | Score: high | Conduct: good",     # 1
    "Level 1 | Score: top | Conduct: top",       # 2, the row that names the level
])]


def test_a_quote_joining_a_heading_and_a_row_is_accepted():
    t = ReviewTools(TABLE, (0, 2), 5, lambda q, k: TABLE, Graph(), 6)
    read = ("read_passages", {"passage": 0, "before": 0, "after": 2})
    gen = Agent(([read], {"decision": "defend", "quote": "Plan levels:", "passage": 0}))
    critic = Agent(([read], {"verdict": "accept", "quote": "Plan levels: ... Level 1 | Score: top", "passage": 2}))
    first = {"verdict": "accept", "quote": "Level 1 | Score: top", "passage": 2}
    outcome, _ = review({**REL, "passage": 2}, first, {1, 2}, gen, critic, t, 3, lambda pos: {"passage_ids": [f"t{pos}"]})
    assert outcome["result"] == "accept" and outcome["span"] == {"passage_ids": ["t2"]}


def test_a_joined_quote_with_an_invented_part_is_not_accepted():
    t = ReviewTools(TABLE, (0, 2), 5, lambda q, k: TABLE, Graph(), 6)
    t.call("read_passages", {"passage": 0, "before": 0, "after": 2})
    from kg.construction.domain.edge_review import _quoted
    assert _quoted("Plan levels: ... Level 1 | Score: top", 2, t)
    assert not _quoted("Plan levels: ... Level 9 | Score: none", 2, t)


def test_a_quote_joined_with_a_slash_is_read_as_pieces_too():
    t = ReviewTools(TABLE, (0, 2), 5, lambda q, k: TABLE, Graph(), 6)
    t.call("read_passages", {"passage": 0, "before": 0, "after": 2})
    from kg.construction.domain.edge_review import _quoted
    assert _quoted("Plan levels: / Level 1 | Score: top", 2, t)  # a table row's own "|" is kept
    assert not _quoted("Plan levels: / Level 9 | Score: none", 2, t)


def test_preload_hands_both_agents_the_passages_around_the_relation():
    seen = []

    class Reader:
        def __init__(self, move):
            self.move = move

        def debate_turn(self, relation, history, t):
            seen.append([c["passage"] for c in relation["context"]])
            return self.move, []
    t = tools(window=(0, 2))
    first = {"verdict": "accept", "quote": "Office X approves plan Y", "passage": 0, "confidence": "medium"}
    gen = Reader({"decision": "defend", "quote": "Plan Y is filed with office X", "passage": 1})
    outcome, _ = review(REL, first, {0}, gen, Reader(ACCEPT1), t, 3, lambda pos: {"passage_ids": [f"p{pos}"]},
                        preload=1)
    assert outcome["result"] == "accept"  # quoted from a preloaded passage, with no tool call
    assert seen == [[0, 1], [0, 1]]  # passage 3 lies outside the window and is never handed over
