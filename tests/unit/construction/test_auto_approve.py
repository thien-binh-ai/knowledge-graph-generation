import pytest
from kg.construction.domain.critique import Verification, Span
from kg.construction.domain.node_draft import NodeDraft
from kg.shared import settings

SPAN = Span(("p1",), "supporting passage")
CAND = {"name": "Test Node", "type": "organization", "facts": ["fact 1"]}

def test_auto_approve_when_enabled(monkeypatch):
    monkeypatch.setattr(settings, "AUTO_APPROVE", True)
    d = NodeDraft.generate("d1", "b1", "doc1", 1, CAND)
    d.record_verification(1, Verification(SPAN, 0.5, 0.5))
    assert d.state == "Rejected"
    d.revise(CAND)
    d.record_verification(2, Verification(SPAN, 0.5, 0.5))
    assert d.state == "Rejected"
    d.revise(CAND)
    d.events.clear()
    d.record_verification(3, Verification(SPAN, 0.5, 0.5))
    assert d.state == "HumanApproved"
    assert d.reviewer == "system:auto_approve"
    assert any(e.name == "NodeDraftHumanApproved" for e in d.events)
