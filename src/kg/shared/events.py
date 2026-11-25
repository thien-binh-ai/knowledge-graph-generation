from dataclasses import dataclass, field
from datetime import datetime, timezone


@dataclass(frozen=True)
class DomainEvent:
    """An event is a name plus JSON-ready data (ids as str). Names are listed per aggregate in analysis §6."""

    name: str
    data: dict
    occurred_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc), compare=False)
