"""§5.2 / §7.2 batch (T4, T12, T14) and §5.5 / §7.5 Agent1Prompt (T12)."""

import pytest

from kg.construction.domain.agent1_prompt import Agent1Prompt, PromptVersion
from kg.construction.domain.batch import ConstructionBatch
from kg.shared import settings
from kg.shared.errors import Rejected


def batch(state: str = "Running") -> ConstructionBatch:
    b = ConstructionBatch.start("b1", "doc1", 1, ["p1"], prompt_version=3)
    if state in ("Settled", "Closed"):
        b.settle(["Accepted"], ["Dropped"], [])
    if state == "Closed":
        b.close(False)
    if state == "Cancelled":
        b.cancel()
    b.events.clear()
    return b


def test_batch_records_exactly_one_prompt_version():
    b = batch()
    assert b.prompt_version == 3
    b.settle(["Accepted"], [], [{"kind": "low recall"}])
    b.close(False)
    assert b.prompt_version == 3  # no command changes it


# §7.2 Settle
def test_settle_when_all_terminal():
    b = batch()
    b.settle(["Accepted", "HumanApproved", "Discarded"], ["Accepted", "Dropped"], [{"kind": "low recall"}])
    assert b.state == "Settled" and b.critiques == [{"kind": "low recall"}]


@pytest.mark.parametrize("nodes,edges", [(["HeldOut"], []), (["Generated"], []), (["Accepted"], ["Ready"])])
def test_settle_rejected_while_drafts_open(nodes, edges):
    with pytest.raises(Rejected, match="drafts open"):
        batch().settle(nodes, edges, [])


@pytest.mark.parametrize("state", ["Settled", "Closed", "Cancelled"])
def test_settle_rejected_after_running(state):
    with pytest.raises(Rejected):
        batch(state).settle([], [], [])


# §7.2 Propose (batch side)
def test_close_settled():
    b = batch("Settled")
    b.close(False)
    assert b.state == "Closed" and b.events[0].name == "NoRevisionNeeded"  # case 37


@pytest.mark.parametrize("state,reason", [("Running", "not settled"), ("Closed", "one proposal per batch"),
                                          ("Cancelled", "cancelled batches propose nothing")])
def test_close_rejected(state, reason):
    with pytest.raises(Rejected, match=reason):
        batch(state).close(True)


# §7.2 Cancel
def test_cancel_running():
    b = batch()
    b.cancel()
    assert b.state == "Cancelled" and b.events[0].name == "BatchCancelled"


@pytest.mark.parametrize("state", ["Settled", "Closed", "Cancelled"])
def test_cancel_rejected(state):
    with pytest.raises(Rejected):
        batch(state).cancel()


# §7.5 Agent1Prompt
def prompt(*states: str) -> Agent1Prompt:
    return Agent1Prompt([PromptVersion(i + 1, f"v{i + 1}", [], s) for i, s in enumerate(states)])


def test_propose_creates_candidate_alongside_active():  # case 36
    p = prompt("Active")
    p.propose("b1", "v2 text", ["rule"])
    assert (p.active.number, p.candidate.number, p.candidate.batch_id) == (1, 2, "b1")
    assert p.events[0].name == "PromptRevisionProposed"


def test_propose_rejected_while_candidate_exists():  # case 40
    with pytest.raises(Rejected, match="candidate already exists"):
        prompt("Active", "Candidate").propose("b2", "v3", [])


def test_propose_over_token_budget_rejected(monkeypatch):  # A17
    monkeypatch.setattr(settings, "PROMPT_TOKEN_BUDGET", 10)
    with pytest.raises(Rejected, match="token budget"):
        prompt("Active").propose("b1", "x" * 100, [])


def test_regression_within_5_points_activates():  # case 38
    p = prompt("Active", "Candidate")
    p.resolve_regression(2, active_rate=97.0, candidate_rate=95.0, sample_size=20)
    assert [v.state for v in p.versions] == ["Superseded", "Active"]
    assert p.versions[1].regression == {"sample_size": 20, "active_rate": 97.0, "candidate_rate": 95.0}


def test_regression_drop_over_5_points_rolls_back():  # case 39
    p = prompt("Active", "Candidate")
    p.resolve_regression(2, active_rate=97.0, candidate_rate=85.0, sample_size=20)
    assert [v.state for v in p.versions] == ["Active", "RolledBack"]
    assert p.events[0].name == "PromptVersionRolledBack"


def test_regression_exactly_5_points_activates():
    p = prompt("Active", "Candidate")
    p.resolve_regression(2, 97.0, 92.0, 20)
    assert p.active.number == 2


def test_regression_empty_sample_activates():  # C18 sweep: 0 nodes → activate without a check
    p = prompt("Active", "Candidate")
    p.resolve_regression(2, None, None, 0)
    assert p.active.number == 2


@pytest.mark.parametrize("states", [("Active",), ("Superseded", "Active"), ("Active", "RolledBack")])
def test_regression_without_candidate_rejected(states):
    with pytest.raises(Rejected, match="no candidate"):
        prompt(*states).resolve_regression(len(states), 90, 90, 20)
