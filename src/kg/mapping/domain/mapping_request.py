from dataclasses import dataclass, field

from kg.shared import settings
from kg.shared.errors import Rejected
from kg.shared.events import DomainEvent


@dataclass
class MappingRequest:
    """§5.8, states per §7.8. Candidates: {node_id, name, score, scores{facts, keywords, semantics, invariants}}."""

    id: str
    input: str
    state: str = "Received"  # Received | Mapped | NoMatch
    signals: dict | None = None
    candidates: list[dict] = field(default_factory=list)
    version: int = 0
    events: list[DomainEvent] = field(default_factory=list, repr=False)

    @classmethod
    def receive(cls, id: str, input: str) -> "MappingRequest":
        if not input or not input.strip():
            raise Rejected("empty input")  # case 46
        r = cls(id, input.strip())
        r.events.append(DomainEvent("MappingRequested", {"request_id": id}))
        return r

    def resolve(self, signals: dict, candidates: list[dict]) -> None:
        """Candidates must be Active roots, read from the graph at this moment."""
        if self.state != "Received":
            raise Rejected("a resolved request is immutable; send a new one")
        self.signals = signals
        self.candidates = sorted(candidates, key=lambda c: c["score"], reverse=True)[: settings.MAP_K]
        best = self.candidates[0]["score"] if self.candidates else 0.0
        self.state = "Mapped" if best >= settings.MAP_MIN_SCORE else "NoMatch"  # NoMatch still lists the nearest
        self.events.append(DomainEvent("InputMapped" if self.state == "Mapped" else "NoMatchFound",
                                       {"request_id": self.id, "best": best}))
