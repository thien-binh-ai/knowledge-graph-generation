from dataclasses import dataclass, field

from kg.shared import settings
from kg.shared.errors import Rejected
from kg.shared.events import DomainEvent


def fits_budget(text: str) -> bool:
    # shortcut: ~4 characters per token; use the LLM's tokenizer if the budget gets tight.
    return len(text) // 4 <= settings.PROMPT_TOKEN_BUDGET


@dataclass
class PromptVersion:
    number: int
    text: str
    rules: list[str]
    state: str  # Candidate | Active | Superseded | RolledBack
    batch_id: str | None = None
    regression: dict | None = None


@dataclass
class Agent1Prompt:
    """§5.5 singleton, per-version states per §7.5. Every version is kept (D10)."""

    versions: list[PromptVersion]
    version: int = 0
    events: list[DomainEvent] = field(default_factory=list, repr=False)
    id: str = "agent1"

    @property
    def active(self) -> PromptVersion:
        return next(v for v in self.versions if v.state == "Active")

    @property
    def candidate(self) -> PromptVersion | None:
        return next((v for v in self.versions if v.state == "Candidate"), None)

    def get(self, number: int) -> PromptVersion:
        return next(v for v in self.versions if v.number == number)

    # C17
    def propose(self, batch_id: str, text: str, rules: list[str]) -> None:
        if self.candidate:
            raise Rejected("a candidate already exists")  # case 40: the batch waits
        if not fits_budget(text):
            raise Rejected("candidate is over the token budget; consolidate its rules (A17)")
        n = max(v.number for v in self.versions) + 1
        self.versions.append(PromptVersion(n, text, list(rules), "Candidate", batch_id))
        self.events.append(DomainEvent("PromptRevisionProposed", {"number": n, "batch_id": batch_id}))

    # C18: pass rates in percent on the same sample under both prompts (A5)
    def resolve_regression(self, number: int, active_rate: float | None, candidate_rate: float | None,
                           sample_size: int) -> None:
        c = self.candidate
        if c is None or c.number != number:
            raise Rejected("no candidate")
        c.regression = {"sample_size": sample_size, "active_rate": active_rate, "candidate_rate": candidate_rate}
        if sample_size == 0 or candidate_rate >= active_rate - settings.REGRESSION_MAX_DROP:
            self.active.state = "Superseded"
            c.state = "Active"  # takes effect from the next batch; accepted nodes are not rebuilt (case 41)
            self.events.append(DomainEvent("PromptVersionActivated", {"number": number, **c.regression}))
        else:
            c.state = "RolledBack"
            self.events.append(DomainEvent("PromptVersionRolledBack", {"number": number, **c.regression}))
