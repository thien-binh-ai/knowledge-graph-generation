from typing import Protocol

from kg.graph.domain.knowledge_node import KnowledgeNode


class SameNodeJudge(Protocol):
    def matches(self, candidate: dict, nodes: list[KnowledgeNode], terms: dict[str, str] | None = None) -> list[bool]:
        """LLM confirmation, per node, that a draft (name, type, facts) and that existing node are the same
        concept (A4). `terms`: the abbreviations the source document defines ({abbr: expansion}) that occur in
        the entries, so the judge reads them as the document does."""


class CommunitySummariser(Protocol):
    def summarise(self, members: list[dict], relations: list[dict]) -> dict:
        """One community: members [{name, type, facts}], relations [{source, type, target}] by name. Returns
        {title, summary, findings: [{text, nodes: [member names]}]}, from the members' facts only."""


class CommunityStore(Protocol):
    def snapshot(self) -> tuple[list[dict], list[tuple[str, str, str]]]:
        """Active roots [{id, name, type, facts: [str]}] and Active relations [(source, type, target)]."""
    def existing(self) -> list[dict]:
        """Stored communities [{id, node_ids, fingerprint, title, summary, findings}]."""
    def replace(self, communities: list[dict]) -> None:
        """Store exactly these communities, in one transaction, under the communities lock."""
