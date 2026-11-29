from dataclasses import dataclass, field

from kg.construction.domain.edge_checks import NO_RELATION
from kg.shared import settings
from kg.shared.errors import Rejected
from kg.shared.events import DomainEvent

TERMINAL = {"Accepted", "Dropped", "NeedsReview"}  # NeedsReview: the review could not decide; a person must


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
    state: str  # Proposed | Ready | Rejected | InReview | Accepted | Dropped | NeedsReview
    source: dict
    target: dict
    type: str
    attempts: list[dict] = field(default_factory=list)  # {number, type, span, supported, critique}
    version: int = 0
    events: list[DomainEvent] = field(default_factory=list, repr=False)
    scope: list[str] = field(default_factory=list)  # passage ids Agent 1 proposed it from
    quote: str = ""  # Agent 1's words for the relation, copied from passage_id
    passage_id: str | None = None

    def _emit(self, name: str, /, **data) -> None:
        self.events.append(DomainEvent(name, {"edge_id": self.id, "batch_id": self.batch_id, **data}))

    @classmethod
    def propose(cls, id, batch_id, document_id, version_number, source: dict, target: dict, type: str,
                scope: list[str] = (), quote: str = "", passage_id: str | None = None) -> "EdgeDraft":
        e = cls(id, batch_id, document_id, version_number, "Proposed", source, target, type.strip().lower(),
                scope=list(scope), quote=quote or "", passage_id=passage_id)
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

    def record_verdict(self, attempt: int, span: dict | None, supported: bool, critique: str | None,
                       **detail) -> None:
        """`detail` (critic verdict, quote-check flags, review history) is kept on the attempt."""
        self.check_verifiable(attempt)
        ok = bool(supported and span)
        critique = None if ok else (critique or "no supporting passage")
        self.attempts[-1].update(span=span, supported=ok, critique=critique, **detail)
        if ok:
            self._accept(span)
        elif attempt >= settings.MAX_ATTEMPTS:
            self._drop(critique)  # A7, case 32
        else:
            self.state = "Rejected"
            self._emit("EdgeDraftRejected", attempt=attempt, critique=critique)

    def claim(self, attempt: int, by: str, at: str) -> None:
        """Mark the open attempt as being checked by the handler of edge `by` (batched round 1, phase 3)."""
        self.check_verifiable(attempt)
        self.attempts[-1]["claim"] = {"by": by, "at": at}

    def resolve_ends(self, source_root: str, target_root: str) -> None:
        """Phase 6: ends follow merges done since they were committed."""
        self.source, self.target = {**self.source, "node_id": source_root}, {**self.target, "node_id": target_root}

    def _accept(self, span: dict) -> None:
        self.state = "Accepted"
        self._emit("EdgeDraftAccepted", source_node=self.source["node_id"], type=self.type,
                   target_node=self.target["node_id"], document_id=self.document_id,
                   version=self.version_number, passage_ids=span["passage_ids"])

    # phase 2: a structural problem goes back to Agent 1 at most once; one a new type cannot fix is dropped
    def reject_structure(self, attempt: int, reason: str, fixable: bool) -> None:
        self.check_verifiable(attempt)
        self.attempts[-1].update(supported=False, critique=reason, structural=True)
        if fixable and not any(a.get("structural") for a in self.attempts[:-1]):
            self.state = "Rejected"
            self._emit("EdgeDraftRejected", attempt=attempt, critique=reason)
        else:
            self._drop(reason)

    # phase 4: the critic rejected it, or accepted it on evidence the quote check does not trust → review
    def flag(self, attempt: int, reasons: list[str], **detail) -> None:
        self.check_verifiable(attempt)
        self.attempts[-1].update(flags=reasons, **detail)
        self.state = "InReview"
        self._emit("EdgeDraftFlagged", attempt=attempt, reasons=reasons)

    def check_reviewable(self, attempt: int) -> None:
        if self.state != "InReview":
            raise Rejected("not in review" if self.state not in TERMINAL else "final")
        if attempt != len(self.attempts):
            raise Rejected(f"attempt {attempt} already reviewed")

    # phase 5: the outcome of the review; nothing ends without its reason and history on the attempt
    def record_review(self, attempt: int, outcome: dict, **detail) -> None:
        self.check_reviewable(attempt)
        result = outcome["result"]
        if result not in ("accept", "drop", "needs_review"):
            raise Rejected(f"unknown review result {result}")
        if outcome.get("type") and outcome["type"].strip().lower() not in NO_RELATION:
            self.type = outcome["type"].strip().lower()
        if outcome.get("reversed"):
            self.source, self.target = self.target, self.source
        span = outcome.get("span")
        ok = result == "accept" and bool(span)
        self.attempts[-1].update(type=self.type, span=span if ok else None, supported=ok,
                                 critique=None if ok else outcome.get("reason") or result, **detail)
        if ok:
            self._accept(span)
        elif result == "drop":
            self._drop(outcome.get("reason") or "withdrawn with a quote")
        else:
            self.state = "NeedsReview"
            self._emit("EdgeDraftNeedsReview", reason=outcome.get("reason") or "undecided")

    # a person settles a relation the review could not decide; it is committed like an agent accept
    def approve(self, reviewer: str, span: dict) -> None:
        if self.state != "NeedsReview":
            raise Rejected("only relations that need review can be approved")
        if not span or not span.get("passage_ids"):
            raise Rejected("an approved relation needs its passage")
        self.attempts[-1].update(span=span, supported=True, critique=None, reviewer=reviewer)
        self._accept(span)

    # C12
    def check_revisable(self) -> None:
        if self.state != "Rejected":
            raise Rejected("not verified" if self.state == "Ready" else f"edge is {self.state}")

    def revise(self, type: str, reverse: bool = False, quote: str | None = None, passage_id: str | None = None) -> None:
        self.check_revisable()
        if type.strip().lower() in NO_RELATION:
            self._drop("Agent 1 withdrew the relation")  # a placeholder type is not a relation
            return
        self.type = type.strip().lower()
        if reverse:
            self.source, self.target = self.target, self.source
        if quote:
            self.quote, self.passage_id = quote, passage_id or self.passage_id
        self._open()

    # C20
    def cancel(self) -> None:
        if self.state in TERMINAL:
            raise Rejected("final")
        self._drop("batch cancelled")

    def _drop(self, reason: str) -> None:
        self.state = "Dropped"
        self._emit("EdgeDraftDropped", reason=reason)
