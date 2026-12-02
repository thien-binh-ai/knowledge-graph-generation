from dataclasses import dataclass, field

from kg.shared.errors import Rejected
from kg.shared.events import DomainEvent


def _union(a: list[str], b: list[str]) -> list[str]:
    return a + [x for x in b if x not in a]


def facts_from(texts: list[str], document_id: str, version: int, passage_ids: list[str]) -> list[dict]:
    """Each fact carries its provenance: the span passages it was verified against (A11)."""
    prov = [{"document_id": document_id, "version": version, "passage_id": p} for p in passage_ids]
    return [{"text": t, "provenance": prov} for t in texts]


@dataclass
class KnowledgeNode:
    """§5.6, states and commands per §7.6."""

    id: str
    state: str  # Active | Merged | Retired
    name: str
    type: str
    facts: list[dict]
    keywords: list[str] = field(default_factory=list)
    invariants: list[str] = field(default_factory=list)
    aliases: list[str] = field(default_factory=list)
    verification: str = "agent"  # agent | human; human once any fact came from a human approval (A16)
    embedding: list[float] | None = field(default=None, repr=False)
    merged_into: str | None = None
    version: int = 0
    events: list[DomainEvent] = field(default_factory=list, repr=False)
    facts_embedding: list[float] | None = field(default=None, repr=False)  # of facts_text(), read by mapping

    def _emit(self, name: str, /, **data) -> None:
        self.events.append(DomainEvent(name, {"node_id": self.id, **data}))

    def embedding_text(self) -> str:
        return f"{self.name}: " + " ".join(f["text"] for f in self.facts)

    def facts_text(self) -> str:
        """What mapping compares the query's facts with: the facts alone, or the name when there are none."""
        return " ".join(f["text"] for f in self.facts) or self.name

    def passage_ids(self) -> set[str]:
        return {p["passage_id"] for f in self.facts for p in f["provenance"]}

    # C13 create
    @classmethod
    def create(cls, id, draft_id, name, type, facts, keywords, invariants, verification) -> "KnowledgeNode":
        if not facts or not all(f["provenance"] for f in facts):
            raise Rejected("an Active node needs at least one fact with provenance")
        n = cls(id, "Active", name, type, [], verification=verification)
        n._add(name, facts, keywords, invariants, [])
        n._emit("NodeCreated", draft_id=draft_id)
        return n

    def _add(self, name, facts, keywords, invariants, aliases) -> None:
        seen = {(f["text"], tuple(p["passage_id"] for p in f["provenance"])) for f in self.facts}
        self.facts += [f for f in facts if (f["text"], tuple(p["passage_id"] for p in f["provenance"])) not in seen]
        self.keywords = _union(self.keywords, [k.lower() for k in keywords])
        self.invariants = _union(self.invariants, invariants)
        self.aliases = _union(self.aliases, [a for a in [name, *aliases] if a and a != self.name])

    # C13 absorb a draft into this root (Active stays Active; Retired is revived, A10)
    def absorb(self, draft_id, name, facts, keywords, invariants, verification) -> None:
        if self.state == "Merged":
            raise Rejected("operate on the root")
        if not facts:
            raise Rejected("nothing to absorb")
        was = self.state
        self._add(name, facts, keywords, invariants, [])
        if verification == "human":
            self.verification = "human"
        self.state = "Active"
        self._emit("NodeRevived" if was == "Retired" else "FactsAbsorbed", draft_id=draft_id)

    # Known-node cache: a draft with no facts that names this node (a mention such as "Ban Giám hiệu") is linked
    # to it, so the edges drafted to it resolve here; it adds its name and keywords, never a fact
    def absorb_mention(self, draft_id, name, keywords, invariants) -> None:
        if self.state != "Active":
            raise Rejected("operate on the root" if self.state == "Merged" else "retired")
        self._add(name, [], keywords, invariants, [])
        self._emit("FactsAbsorbed", draft_id=draft_id)  # P7: edges waiting on the draft see this node

    # C13 merge (union): this node joins `root`; facts and provenance move to it
    def merge_into(self, root: "KnowledgeNode") -> None:
        if self.state != "Active":
            raise Rejected("operate on the root" if self.state == "Merged" else "retired")
        if root.state != "Active" or root.id == self.id:
            raise Rejected("can only merge into another Active root")
        root._add(self.name, self.facts, self.keywords, self.invariants, self.aliases)
        if self.verification == "human":
            root.verification = "human"
        self.facts, self.state, self.merged_into = [], "Merged", root.id
        self._emit("NodesMerged", absorbed_id=self.id, root_id=root.id)

    # C15
    def remove_provenance(self, passage_ids: set[str]) -> None:
        if self.state == "Retired":
            raise Rejected("no provenance left")
        if self.state == "Merged":
            raise Rejected("redirected to the root")  # its provenance moved on merge
        # a fact verified against a window loses support when any sentence of the window is gone
        keep = [f for f in self.facts if not any(p["passage_id"] in passage_ids for p in f["provenance"])]
        if len(keep) == len(self.facts):
            return
        self.facts = keep
        self._emit("ProvenanceRemoved", passage_ids=sorted(passage_ids))
        if not keep:
            self.state = "Retired"  # kept for history, never a mapping candidate
            self._emit("NodeRetired")  # P13 → its relations are retired

    def split(self) -> None:
        raise Rejected("undoing a merge is not supported (A8)")
