"""§5.3 / §7.3: verify (T5, T6), revise and hold out (T7), review (T10), batch cancelled (T14)."""

import pytest

from kg.construction.domain.critique import Span, Verification
from kg.construction.domain.node_draft import NodeDraft
from kg.shared.errors import Rejected

SPAN = Span(("p1",), "The login timeout is at most 5 s.")
CAND = {"name": "Login timeout", "type": "requirement", "facts": ["The login timeout is at most 5 s."],
        "keywords": ["timeout"], "invariants": ["timeout <= 5 s"]}


def ok() -> Verification:
    return Verification(SPAN, 0.93, 0.91)


def bad() -> Verification:
    return Verification(SPAN, 0.5, 0.5)


def draft(state: str = "Generated") -> NodeDraft:
    d = NodeDraft.generate("d1", "b1", "doc1", 1, CAND)
    if state == "Rejected":
        d.record_verification(1, bad())
    elif state == "Accepted":
        d.record_verification(1, ok())
    elif state in ("HeldOut", "HumanApproved", "Discarded"):
        for n in (1, 2):
            d.record_verification(n, bad())
            d.revise(CAND)
        d.record_verification(3, bad())
        if state == "HumanApproved":
            d.approve("ann")
        if state == "Discarded":
            d.discard("ann")
    d.events.clear()
    return d


def kind(d: NodeDraft) -> str:
    return d.attempts[-1]["critique"]["kind"]


# T5: acceptance rule and critique kinds
def test_accepted_when_span_and_p_r_at_least_090():  # case 12
    d = draft()
    d.record_verification(1, Verification(SPAN, 0.93, 0.91))
    assert d.state == "Accepted"
    assert d.events[0].name == "NodeDraftAccepted" and d.events[0].data["passage_ids"] == ["p1"]


@pytest.mark.parametrize("p,r,expected", [(0.95, 0.86, "low recall"), (0.84, 0.92, "low precision"),
                                          (0.90, 0.90, None), (0.899, 0.95, "low precision")])
def test_threshold_and_kinds(p, r, expected):  # cases 13, 14
    d = draft()
    d.record_verification(1, Verification(SPAN, p, r))
    assert (d.state, d.attempts[-1]["critique"] and kind(d)) == (("Accepted", None) if expected is None else ("Rejected", expected))


def test_no_span_is_unsupported():  # case 15
    d = draft()
    d.record_verification(1, Verification(None))
    assert (d.state, kind(d)) == ("Rejected", "unsupported")


def test_empty_facts_is_unsupported():
    d = NodeDraft.generate("d1", "b1", "doc1", 1, {**CAND, "facts": []})
    d.record_verification(1, ok())
    assert kind(d) == "unsupported"


def test_span_from_agent1_is_ignored():  # case 18
    d = NodeDraft.generate("d1", "b1", "doc1", 1, {**CAND, "span": "made-up support"})
    assert "span" not in d.candidate and d.attempts[0]["span"] is None
    d.record_verification(1, ok())
    assert d.attempts[0]["span"]["text"] == SPAN.text


# T6: contradiction veto (A2)
def test_contradiction_vetoes_a_passing_score():  # case 48
    d = draft()
    d.record_verification(1, Verification(SPAN, 0.94, 0.93, contradiction="draft says timeout >= 5 s, span says <= 5 s"))
    assert (d.state, kind(d)) == ("Rejected", "contradiction")


def test_no_contradiction_accepts():  # case 12 re-run
    d = draft()
    d.record_verification(1, Verification(SPAN, 0.94, 0.93, contradiction=None))
    assert d.state == "Accepted"


# §7.3 Verify column
@pytest.mark.parametrize("state", ["Rejected", "Accepted", "HeldOut", "HumanApproved", "Discarded"])
def test_verify_rejected_outside_generated(state):
    d = draft(state)
    with pytest.raises(Rejected):
        d.record_verification(len(d.attempts), ok())


def test_verify_same_attempt_twice_rejected():  # idempotent per attempt (case 17)
    d = draft()
    d.record_verification(1, bad())
    d.revise(CAND)
    with pytest.raises(Rejected, match="already verified"):
        d.record_verification(1, ok())


# T7: revise and hold out
def test_third_failure_is_held_out_not_committed():  # case 16
    d = draft("Rejected")
    d.revise(CAND)
    d.record_verification(2, bad())
    d.revise(CAND)
    d.events.clear()
    d.record_verification(3, bad())
    assert d.state == "HeldOut" and [e.name for e in d.events] == ["NodeDraftHeldOut"]
    assert len(d.attempts) == 3


def test_revise_opens_next_attempt():
    d = draft("Rejected")
    d.revise({**CAND, "facts": ["fixed"]})
    assert (d.state, len(d.attempts), d.candidate["facts"]) == ("Generated", 2, ["fixed"])
    assert d.events[0].name == "NodeDraftRevised" and d.events[0].data["attempt"] == 2


@pytest.mark.parametrize("state,reason", [("Generated", "not verified yet"), ("Accepted", "final"),
                                          ("HeldOut", "attempts exhausted"), ("HumanApproved", "final"),
                                          ("Discarded", "final")])
def test_revise_rejected(state, reason):  # case 20 and the rest of the Revise column
    with pytest.raises(Rejected, match=reason):
        draft(state).revise(CAND)


# T10: review (§7.3 Approve / Discard columns)
def test_approve_held_out_with_edits():  # case 21 (domain part)
    d = draft("HeldOut")
    d.approve("ann", {"facts": ["The login timeout is 5 s at most."]})
    assert d.state == "HumanApproved" and d.reviewer == "ann" and d.reviewed_at
    e = d.events[0]
    assert (e.name, e.data["verification"], e.data["facts"]) == (
        "NodeDraftHumanApproved", "human", ["The login timeout is 5 s at most."])


@pytest.mark.parametrize("state", ["Generated", "Rejected", "Accepted", "HumanApproved", "Discarded"])
def test_approve_rejected_unless_held_out(state):  # case 23
    with pytest.raises(Rejected):
        draft(state).approve("ann")


def test_approve_without_any_span_rejected():
    d = NodeDraft.generate("d1", "b1", "doc1", 1, CAND)
    for n in (1, 2):
        d.record_verification(n, Verification(None))
        d.revise(CAND)
    d.record_verification(3, Verification(None))
    with pytest.raises(Rejected, match="no provenance"):
        d.approve("ann")


def test_discard_held_out():
    d = draft("HeldOut")
    d.discard("ann")
    assert d.state == "Discarded" and d.events[0].name == "NodeDraftDiscarded"


@pytest.mark.parametrize("state", ["Generated", "Rejected", "Accepted", "HumanApproved", "Discarded"])
def test_discard_rejected_unless_held_out(state):
    with pytest.raises(Rejected):
        draft(state).discard("ann")


# T14: §7.3 "Batch cancelled" column
@pytest.mark.parametrize("state", ["Generated", "Rejected", "HeldOut"])
def test_cancel_discards_open_drafts(state):
    d = draft(state)
    d.cancel()
    assert d.state == "Discarded"


@pytest.mark.parametrize("state", ["Accepted", "HumanApproved", "Discarded"])
def test_cancel_rejected_for_final_drafts(state):
    with pytest.raises(Rejected):
        draft(state).cancel()


# C7 shortcut: a draft whose name and type match an Active node skips Agent 2
def test_accept_known_skips_the_critic_and_cites_its_scope():
    d = NodeDraft.generate("d1", "b1", "doc1", 1, CAND, scope=["p1", "p2"])
    d.events.clear()
    d.accept_known(1, "n9")
    e = d.events[0]
    assert d.state == "Accepted" and e.name == "NodeDraftAccepted"
    assert e.data["known_node_id"] == "n9" and e.data["passage_ids"] == ["p1", "p2"]


def test_accept_known_needs_a_scope():
    with pytest.raises(Rejected, match="no scope"):
        draft().accept_known(1, "n9")


@pytest.mark.parametrize("state", ["Accepted", "Rejected", "HeldOut"])
def test_accept_known_rejected_outside_generated(state):
    with pytest.raises(Rejected):
        draft(state).accept_known(len(draft(state).attempts), "n9")
