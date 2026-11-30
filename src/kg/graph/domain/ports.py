from typing import Protocol

from kg.graph.domain.knowledge_node import KnowledgeNode


class SameNodeJudge(Protocol):
    def matches(self, candidate: dict, nodes: list[KnowledgeNode], terms: dict[str, str] | None = None) -> list[bool]:
        """LLM confirmation, per node, that a draft (name, type, facts) and that existing node are the same
        concept (A4). `terms`: the abbreviations the source document defines ({abbr: expansion}) that occur in
        the entries, so the judge reads them as the document does."""
