from dataclasses import dataclass, field

from kg.shared.errors import Rejected
from kg.shared.events import DomainEvent


@dataclass
class Relation:
    """§5.7, states and commands per §7.7. Ends are stored as root ids; P10 rewrites them after a merge."""

    id: str
    source: str
    type: str
    target: str
    state: str  # Active | Retired
    provenance: list[dict]  # {document_id, version, passage_id, edge_draft_id}
    version: int = 0
    events: list[DomainEvent] = field(default_factory=list, repr=False)

    def _emit(self, name: str, /, **data) -> None:
        self.events.append(DomainEvent(name, {"relation_id": self.id, **data}))

    # C14 new triple
    @classmethod
    def link(cls, id, source, type, target, provenance) -> "Relation":
        if source == target:
            raise Rejected("self-loop")
        if not provenance:
            raise Rejected("a relation needs provenance")
        r = cls(id, source, type.strip().lower(), target, "Active", list(provenance))
        r._emit("RelationLinked", source=source, type=r.type, target=target)
        return r

    # C14 same triple again (case 34), or re-link a Retired one
    def add_provenance(self, provenance: list[dict]) -> None:
        if self.source == self.target:
            raise Rejected("self-loop")  # a relation retired as a self-loop stays retired
        self.provenance += [p for p in provenance if p not in self.provenance]
        if self.state == "Retired":
            self.state = "Active"
            self._emit("RelationLinked", source=self.source, type=self.type, target=self.target)
        else:
            self._emit("RelationProvenanceAdded")

    # C15
    def remove_provenance(self, passage_ids: set[str]) -> None:
        if self.state == "Retired":
            raise Rejected("already retired")
        keep = [p for p in self.provenance if p["passage_id"] not in passage_ids]
        if len(keep) == len(self.provenance):
            return
        self.provenance = keep
        if not keep:
            self._retire("no provenance left")

    # P13
    def endpoint_retired(self) -> None:
        if self.state == "Retired":
            raise Rejected("already retired")
        self._retire("endpoint retired")

    # P10: ends now resolve to these roots
    def endpoints_merged(self, source_root: str, target_root: str) -> None:
        if self.state == "Retired":
            raise Rejected("already retired")
        self.source, self.target = source_root, target_root
        if source_root == target_root:
            self._retire("self-loop after merge")  # case 35

    def retire_as_duplicate_of(self, other: "Relation") -> None:
        other.add_provenance(self.provenance)
        self._retire(f"duplicate of {other.id}")

    def _retire(self, reason: str) -> None:
        self.state = "Retired"
        self._emit("RelationRetired", reason=reason)
