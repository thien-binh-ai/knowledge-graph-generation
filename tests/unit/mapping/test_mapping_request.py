"""§5.8 / §7.8 (T15)."""

import pytest

from kg.mapping.domain.mapping_request import MappingRequest
from kg.shared.errors import Rejected


def cand(i: int, score: float) -> dict:
    return {"node_id": f"n{i}", "name": f"N{i}", "score": score, "scores": {}}


def test_at_most_k_candidates_best_first():  # case 42
    r = MappingRequest.receive("r1", "the timeout of the login request must be under 5 s")
    r.resolve({}, [cand(i, i / 10) for i in range(9)])
    assert [c["node_id"] for c in r.candidates] == ["n8", "n7", "n6", "n5", "n4"]
    assert r.state == "Mapped"


def test_best_below_075_is_no_match_with_nearest():  # case 43
    r = MappingRequest.receive("r1", "x")
    r.resolve({}, [cand(1, 0.62), cand(2, 0.40)])
    assert r.state == "NoMatch" and len(r.candidates) == 2 and r.events[-1].name == "NoMatchFound"


def test_exactly_075_maps():
    r = MappingRequest.receive("r1", "x")
    r.resolve({}, [cand(1, 0.75)])
    assert r.state == "Mapped"


@pytest.mark.parametrize("text", ["", "   "])
def test_empty_input_rejected(text):  # case 46
    with pytest.raises(Rejected, match="empty"):
        MappingRequest.receive("r1", text)


def test_no_candidates_is_no_match():  # case 47 (domain part)
    r = MappingRequest.receive("r1", "x")
    r.resolve({}, [])
    assert r.state == "NoMatch" and r.candidates == []


@pytest.mark.parametrize("first", [[cand(1, 0.9)], []])
def test_immutable_once_resolved(first):  # §7.8 Mapped and NoMatch rows
    r = MappingRequest.receive("r1", "x")
    r.resolve({}, first)
    with pytest.raises(Rejected, match="immutable"):
        r.resolve({}, [cand(2, 0.99)])
