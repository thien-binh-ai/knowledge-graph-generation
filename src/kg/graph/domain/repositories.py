from typing import Protocol

from kg.graph.domain.knowledge_node import KnowledgeNode
from kg.graph.domain.relation import Relation


class NodeRepository(Protocol):
    def get(self, id: str) -> KnowledgeNode | None: ...
    def save(self, n: KnowledgeNode) -> None: ...
    def find(self, id: str) -> str:
        """Root id, compressing the path (case 30)."""
    def members(self, root_id: str) -> list[str]:
        """The root and every node merged into it, directly or not."""
    def similar(self, vector: list[float], min_cosine: float, name: str = "") -> list[tuple[KnowledgeNode, float]]:
        """Non-merged nodes at cosine ≥ min_cosine, nearest first; then those whose name, without its (qualifier),
        is the same as `name`'s, at any cosine above min_cosine."""
    def with_passages(self, passage_ids: list[str]) -> list[KnowledgeNode]: ...
    def committed(self, draft_id: str) -> bool: ...
    def mark_committed(self, draft_id: str, node_id: str) -> None: ...


class RelationRepository(Protocol):
    def get(self, id: str) -> Relation | None: ...
    def save(self, r: Relation) -> None: ...
    def by_triple(self, source: str, type: str, target: str) -> Relation | None:
        """The Active relation with this triple, else the latest Retired one."""
    def touching(self, node_ids: list[str]) -> list[Relation]:
        """Active relations with an end in node_ids."""
    def with_passages(self, passage_ids: list[str]) -> list[Relation]: ...
    def committed(self, edge_draft_id: str) -> bool: ...
    def mark_committed(self, edge_draft_id: str, relation_id: str) -> None: ...


class GraphUnitOfWork(Protocol):
    """Entering takes the graph lock: every write to the graph is serialised (A9, D5)."""

    nodes: NodeRepository
    relations: RelationRepository

    def reading(self) -> "GraphUnitOfWork":
        """The same repositories in a transaction that does not take the graph lock: for reads only."""

    def __enter__(self) -> "GraphUnitOfWork": ...
    def __exit__(self, *exc) -> bool | None: ...
