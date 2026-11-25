from typing import Protocol

from kg.graph.domain.knowledge_node import KnowledgeNode


class SameNodeJudge(Protocol):
    def matches(self, candidate: dict, nodes: list[KnowledgeNode]) -> list[bool]:
        """LLM confirmation, per node, that a draft (name, type, facts) and that existing node are the same
        concept (A4). One call for all candidates: the cosine prefilter often lets many through."""
