from dataclasses import dataclass, field

from kg.construction.domain import edge_draft, node_draft
from kg.shared.errors import Rejected
from kg.shared.events import DomainEvent


@dataclass
class ConstructionBatch:
    """§5.2, states and commands per §7.2. The prompt version is fixed at start (one per batch)."""

    id: str
    document_id: str
    version_number: int
    passage_ids: list[str]
    prompt_version: int
    state: str = "Running"  # Running | Settled | Closed | Cancelled
    critiques: list[dict] = field(default_factory=list)
    version: int = 0
    events: list[DomainEvent] = field(default_factory=list, repr=False)

    def _emit(self, name: str, /, **data) -> None:
        self.events.append(DomainEvent(name, {"batch_id": self.id, "document_id": self.document_id, **data}))

    # C5
    @classmethod
    def start(cls, id, document_id, version_number, passage_ids, prompt_version) -> "ConstructionBatch":
        b = cls(id, document_id, version_number, list(passage_ids), prompt_version)
        b._emit("BatchStarted", version=version_number, prompt_version=prompt_version)
        return b

    # C16
    def settle(self, node_states: list[str], edge_states: list[str], critiques: list[dict]) -> None:
        if self.state != "Running":
            raise Rejected({"Settled": "already settled", "Cancelled": "cancelled"}.get(self.state, "closed"))
        if not (set(node_states) <= node_draft.TERMINAL and set(edge_states) <= edge_draft.TERMINAL):
            raise Rejected("drafts open")
        self.state, self.critiques = "Settled", critiques
        self._emit("BatchSettled")

    # C17 (batch side): a proposal was made (Agent1Prompt emits PromptRevisionProposed) or not needed
    def close(self, proposed: bool, reason: str = "no critiques") -> None:
        if self.state != "Settled":
            raise Rejected({"Running": "batch not settled", "Closed": "one proposal per batch",
                            "Cancelled": "cancelled batches propose nothing"}[self.state])
        self.state = "Closed"
        if not proposed:
            self._emit("NoRevisionNeeded", reason=reason)

    # C20
    def cancel(self) -> None:
        if self.state != "Running":
            raise Rejected("already cancelled" if self.state == "Cancelled" else "results already committed")
        self.state = "Cancelled"
        self._emit("BatchCancelled")
