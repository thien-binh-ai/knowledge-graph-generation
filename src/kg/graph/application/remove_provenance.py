from kg.graph.domain.repositories import GraphUnitOfWork
from kg.semantic.ports import Embedder


def remove_provenance(uow: GraphUnitOfWork, embedder: Embedder, passage_ids: list[str]) -> None:
    """C15 (P3, on PassagesRemoved), under the graph lock. A node losing its last fact is Retired (P13 follows)."""
    ids = set(passage_ids)
    with uow:
        for node in uow.nodes.with_passages(passage_ids):
            node.remove_provenance(ids)
            if node.state == "Active":
                # both vectors reflect the current facts
                node.embedding, node.facts_embedding = embedder.embed([node.embedding_text(), node.facts_text()])
            uow.nodes.save(node)
        for rel in uow.relations.with_passages(passage_ids):
            rel.remove_provenance(ids)
            uow.relations.save(rel)


def retire_relations_of(uow: GraphUnitOfWork, node_id: str) -> None:
    """P13 (on NodeRetired)."""
    with uow:
        for rel in uow.relations.touching(uow.nodes.members(node_id)):
            rel.endpoint_retired()
            uow.relations.save(rel)
