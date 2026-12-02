from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone

from kg.construction.domain.critique import Verification, critique_for
from kg.shared import settings
from kg.shared.errors import Rejected
from kg.shared.events import DomainEvent

TERMINAL = {"Accepted", "HumanApproved", "Discarded"}
CANDIDATE_KEYS = ("name", "type", "facts", "keywords", "invariants")


def _candidate(c: dict) -> dict:
    """Keep only the node content. A span Agent 1 proposes is dropped: Agent 2 retrieves its own (case 18)."""
    return {"name": c.get("name", ""), "type": c.get("type", ""), "facts": list(c.get("facts", [])),
            "keywords": list(c.get("keywords", [])), "invariants": list(c.get("invariants", []))}


@dataclass
class NodeDraft:
    """§5.3, states and commands per §7.3."""

    id: str
    batch_id: str
    document_id: str
    version_number: int
    state: str  # Generated | Rejected | Accepted | HeldOut | HumanApproved | Discarded
    attempts: list[dict]  # {number, candidate, span, p, r, critique}
    reviewer: str | None = None
    reviewed_at: str | None = None
    version: int = 0
    events: list[DomainEvent] = field(default_factory=list, repr=False)
    scope: list[str] = field(default_factory=list)  # passage ids Agent 1 drafted it from; revisions see only these

    @property
    def candidate(self) -> dict:
        return self.attempts[-1]["candidate"]

    def _emit(self, name: str, /, **data) -> None:
        self.events.append(DomainEvent(name, {"draft_id": self.id, "batch_id": self.batch_id, **data}))

    def _open(self, candidate: dict) -> None:
        self.attempts.append({"number": len(self.attempts) + 1, "candidate": _candidate(candidate),
                              "span": None, "p": None, "r": None, "critique": None})
        self.state = "Generated"

    # C6
    @classmethod
    def generate(cls, id: str, batch_id: str, document_id: str, version_number: int, candidate: dict,
                 scope: list[str] = ()) -> "NodeDraft":
        d = cls(id, batch_id, document_id, version_number, "Generated", [], scope=list(scope))
        d._open(candidate)
        d._emit("NodeDraftGenerated", attempt=1)
        return d

    # C7
    def check_verifiable(self, attempt: int) -> None:
        if self.state != "Generated":
            raise Rejected({"Rejected": "waiting for revision", "HeldOut": "attempts exhausted"}.get(self.state, "final"))
        if attempt != len(self.attempts):
            raise Rejected(f"attempt {attempt} already verified")  # idempotent per attempt (D6, case 17)

    def record_verification(self, attempt: int, v: Verification) -> None:
        self.check_verifiable(attempt)
        critique = critique_for(self.candidate["facts"], v)
        span = v.span and {"passage_ids": list(v.span.passage_ids), "text": v.span.text}
        self.attempts[-1].update(span=span, p=v.p, r=v.r, critique=critique)
        if critique is None:
            self.state = "Accepted"
            self._emit("NodeDraftAccepted", **self._commit_data(span, "agent"))
        elif attempt >= settings.MAX_ATTEMPTS:
            if settings.AUTO_APPROVE and span:
                # Auto-approve without requiring human review
                self.state, self.reviewer, self.reviewed_at = "HumanApproved", "system:auto_approve", _now()
                self._emit("NodeDraftHumanApproved", **self._commit_data(span, "auto_approve"), reviewer=self.reviewer)
            else:
                self.state = "HeldOut"  # case 16: review queue, not committed
                self._emit("NodeDraftHeldOut", critique=critique)
        else:
            self.state = "Rejected"
            self._emit("NodeDraftRejected", attempt=attempt, critique=critique)

    # C7 shortcut: an Active node of the same name and type exists, so Agent 2 is skipped and the draft joins
    # that node. Its facts cite the passages it was drafted from (its scope), not a span Agent 2 checked.
    def accept_known(self, attempt: int, node_id: str) -> None:
        self.check_verifiable(attempt)
        if not self.scope:
            raise Rejected("no scope to cite")
        span = {"passage_ids": list(self.scope), "text": ""}
        self.attempts[-1].update(span=span, critique=None, known_node_id=node_id)
        self.state = "Accepted"
        self._emit("NodeDraftAccepted", **self._commit_data(span, "agent"), known_node_id=node_id)

    # C8
    def check_revisable(self) -> None:
        if self.state != "Rejected":
            raise Rejected({"Generated": "not verified yet", "HeldOut": "attempts exhausted"}.get(self.state, "final"))

    def revise(self, candidate: dict) -> None:
        self.check_revisable()
        self._open(candidate)
        self._emit("NodeDraftRevised", attempt=len(self.attempts))

    # C9
    def approve(self, reviewer: str, edits: dict | None = None) -> None:
        if self.state != "HeldOut":
            raise Rejected("already approved" if self.state == "HumanApproved" else "only held-out drafts can be approved")
        span = next((a["span"] for a in reversed(self.attempts) if a["span"]), None)
        if span is None:
            raise Rejected("no attempt found a supporting passage, so the node would have no provenance; discard it")
        if edits:
            self.attempts[-1]["candidate"] = _candidate({**self.candidate, **edits})
        self.state, self.reviewer, self.reviewed_at = "HumanApproved", reviewer, _now()
        self._emit("NodeDraftHumanApproved", **self._commit_data(span, "human"), reviewer=reviewer)

    # C10
    def discard(self, reviewer: str) -> None:
        if self.state != "HeldOut":
            raise Rejected("already committed" if self.state == "HumanApproved" else "only held-out drafts can be discarded")
        self.state, self.reviewer, self.reviewed_at = "Discarded", reviewer, _now()
        self._emit("NodeDraftDiscarded")

    # C20
    def cancel(self) -> None:
        if self.state not in ("Generated", "Rejected", "HeldOut"):
            raise Rejected("already committed" if self.state == "Accepted" else "final")
        self.state = "Discarded"
        self._emit("NodeDraftDiscarded")

    def _commit_data(self, span: dict, verification: str) -> dict:
        c = self.candidate
        return {"document_id": self.document_id, "version": self.version_number, "verification": verification,
                "passage_ids": span["passage_ids"], **{k: c[k] for k in CANDIDATE_KEYS}}

    def to_data(self) -> dict:
        d = asdict(self)
        return {k: d[k] for k in ("document_id", "version_number", "attempts", "reviewer", "reviewed_at", "scope")}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()
