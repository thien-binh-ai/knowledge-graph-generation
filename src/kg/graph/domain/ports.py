from typing import Protocol

from kg.graph.domain.knowledge_node import KnowledgeNode


class SameNodeJudge(Protocol):
    def same(self, candidate: dict, node: KnowledgeNode) -> bool:
        """LLM confirmation that a draft (name, type, facts) and an existing node are the same concept (A4)."""
