"""§5.4 / §7.4 (T11)."""

import pytest

from kg.construction.domain.edge_draft import EdgeDraft, endpoint
from kg.shared.errors import Rejected

SPAN = {"passage_ids": ["p1"], "text": "A uses B."}


def edge(state: str = "Proposed") -> EdgeDraft:
    e = EdgeDraft.propose("e1", "b1", "doc1", 1, endpoint(draft_id="dA"), endpoint(draft_id="dB"), "Uses")
    if state != "Proposed":
        e.endpoint_committed("dA", "nA")
        e.endpoint_committed("dB", "nB") if e.state == "Proposed" else None
    if state == "Rejected":
        e.record_verdict(1, None, False, "no")
    if state == "Accepted":
        e.record_verdict(1, SPAN, True, None)
    if state == "Dropped":
        e.endpoint_discarded()
    e.events.clear()
    return e


def test_ready_when_both_endpoints_committed():
    e = edge()
    e.endpoint_committed("dA", "nA")
    assert e.state == "Proposed"
    e.endpoint_committed("dB", "nB")
    assert e.state == "Ready" and [x.name for x in e.events] == ["EdgeDraftReady"] and e.type == "uses"


def test_existing_nodes_are_ready_at_once():
    e = EdgeDraft.propose("e1", "b1", "doc1", 1, endpoint(node_id="n1"), endpoint(node_id="n2"), "uses")
    assert e.state == "Ready"


@pytest.mark.parametrize("state", ["Ready", "Rejected", "Accepted", "Dropped"])
def test_endpoints_committed_only_when_proposed(state):
    with pytest.raises(Rejected):
        edge(state).endpoint_committed("dA", "nA")


def test_verify_accepted():  # case 31 (domain part)
    e = edge("Ready")
    e.record_verdict(1, SPAN, True, None)
    assert e.state == "Accepted"
    data = e.events[0].data
    assert (data["source_node"], data["type"], data["target_node"], data["passage_ids"]) == ("nA", "uses", "nB", ["p1"])


def test_supported_without_span_is_not_accepted():
    e = edge("Ready")
    e.record_verdict(1, None, True, None)
    assert e.state == "Rejected"


def test_three_failures_drop():  # case 32, A7
    e = edge("Ready")
    for n in (1, 2):
        e.record_verdict(n, None, False, "not stated")
        e.revise("relates to")
    e.record_verdict(3, None, False, "not stated")
    assert e.state == "Dropped" and e.events[-1].name == "EdgeDraftDropped" and len(e.attempts) == 3


@pytest.mark.parametrize("state", ["Proposed", "Rejected", "Accepted", "Dropped"])
def test_verify_only_when_ready(state):
    with pytest.raises(Rejected):
        edge(state).record_verdict(1, SPAN, True, None)


def test_revise_rejected_edge():
    e = edge("Rejected")
    e.revise("Depends On")
    assert (e.state, e.type, len(e.attempts)) == ("Ready", "depends on", 2)


@pytest.mark.parametrize("state", ["Proposed", "Ready", "Accepted", "Dropped"])
def test_revise_only_when_rejected(state):
    with pytest.raises(Rejected):
        edge(state).revise("x")


@pytest.mark.parametrize("state", ["Proposed", "Ready", "Rejected"])
def test_endpoint_discarded_drops(state):  # cases 22, 33
    e = edge(state)
    e.endpoint_discarded()
    assert e.state == "Dropped"


@pytest.mark.parametrize("state", ["Accepted", "Dropped"])
def test_endpoint_discarded_after_final_rejected(state):
    with pytest.raises(Rejected):
        edge(state).endpoint_discarded()


@pytest.mark.parametrize("placeholder", ["none", "None ", "withdrawn", ""])
def test_revising_to_a_placeholder_type_drops_the_edge(placeholder):
    e = edge("Rejected")
    e.revise(placeholder)
    assert e.state == "Dropped" and e.events[-1].data["reason"] == "Agent 1 withdrew the relation"
