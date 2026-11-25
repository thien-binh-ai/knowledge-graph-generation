from dataclasses import dataclass, field

from kg.shared import settings
from kg.shared.errors import Rejected
from kg.shared.events import DomainEvent

TERMINAL = {"Accepted", "Dropped"}
NO_RELATION = {"", "none", "no relation", "withdrawn", "n/a", "null", "unrelated"}


def endpoint(draft_id: str | None = None, node_id: str | None = None) -> dict:
    """An edge end: a NodeDraft of the same batch (node_id filled in once committed), or an existing node."""
    return {"draft_id": draft_id, "node_id": node_id}


@dataclass
class EdgeDraft:
    """§5.4, states and commands per §7.4."""

    id: str
    batch_id: str
    document_id: str
    version_number: int
    state: str  # Proposed | Ready | Rejected | Accepted | Dropped
    source: dict
    target: dict
    type: str
    attempts: list[dict] = field(default_factory=list)  # {number, type, span, supported, critique}
    version: int = 0
    events: list[DomainEvent] = field(default_factory=list, repr=False)
    scope: list[str] = field(default_factory=list)  # passage ids Agent 1 proposed it from

    def _emit(self, name: str, /, **data) -> None:
        self.events.append(DomainEvent(name, {"edge_id": self.id, "batch_id": self.batch_id, **data}))

    @classmethod
    def propose(cls, id, batch_id, document_id, version_number, source: dict, target: dict, type: str,
                scope: list[str] = ()) -> "EdgeDraft":
        e = cls(id, batch_id, document_id, version_number, "Proposed", source, target, type.strip().lower(),
                scope=list(scope))
        e._emit("EdgeDraftProposed")
        e._ready_if_resolved()
        return e

    def _ready_if_resolved(self) -> None:
        if self.source["node_id"] and self.target["node_id"]:
            self._open()

    def _open(self) -> None:
        self.attempts.append({"number": len(self.attempts) + 1, "type": self.type,
                              "span": None, "supported": None, "critique": None})
        self.state = "Ready"
        self._emit("EdgeDraftReady", attempt=len(self.attempts))  # P7 → verify

    # P7: an endpoint draft was committed as (or into) node_id
    def endpoint_committed(self, draft_id: str, node_id: str) -> None:
        if self.state != "Proposed":
            raise Rejected("already ready" if self.state == "Ready" else f"edge is {self.state}")
        for ep in (self.source, self.target):
            if ep["draft_id"] == draft_id:
                ep["node_id"] = node_id
        self._ready_if_resolved()

    # P7 / case 22, 33
    def endpoint_discarded(self) -> None:
        if self.state in TERMINAL:
            raise Rejected("already linked" if self.state == "Accepted" else "already dropped")
        self._drop("endpoint discarded")

    # C11
    def check_verifiable(self, attempt: int) -> None:
        if self.state != "Ready":
            raise Rejected({"Proposed": "endpoints not committed", "Rejected": "waiting for revision"}.get(self.state, "final"))
        if attempt != len(self.attempts):
            raise Rejected(f"attempt {attempt} already verified")

    def record_verdict(self, attempt: int, span: dict | None, supported: bool, critique: str | None) -> None:
        self.check_verifiable(attempt)
        ok = bool(supported and span)
        critique = None if ok else (critique or "no supporting passage")
        self.attempts[-1].update(span=span, supported=ok, critique=critique)
        if ok:
            self.state = "Accepted"
            self._emit("EdgeDraftAccepted", source_node=self.source["node_id"], type=self.type,
                       target_node=self.target["node_id"], document_id=self.document_id,
                       version=self.version_number, passage_ids=span["passage_ids"])
        elif attempt >= settings.MAX_ATTEMPTS:
            self._drop(critique)  # A7, case 32
        else:
            self.state = "Rejected"
            self._emit("EdgeDraftRejected", attempt=attempt, critique=critique)

    # C12
    def check_revisable(self) -> None:
        if self.state != "Rejected":
            raise Rejected("not verified" if self.state == "Ready" else f"edge is {self.state}")

    def revise(self, type: str) -> None:
        self.check_revisable()
        if type.strip().lower() in NO_RELATION:
            self._drop("Agent 1 withdrew the relation")  # a placeholder type is not a relation
            return
        self.type = type.strip().lower()
        self._open()

    # C20
    def cancel(self) -> None:
        if self.state in TERMINAL:
            raise Rejected("final")
        self._drop("batch cancelled")

    def _drop(self, reason: str) -> None:
        self.state = "Dropped"
        self._emit("EdgeDraftDropped", reason=reason)
