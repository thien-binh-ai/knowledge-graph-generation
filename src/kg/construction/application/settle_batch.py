from kg.construction.domain.repositories import ConstructionUnitOfWork
from kg.shared.errors import NotFound


def settle_batch(uow: ConstructionUnitOfWork, batch_id: str) -> None:
    """C16 (P11), tried whenever a draft of the batch reaches a terminal state; rejected while drafts are open."""
    with uow:
        batch = uow.batches.get(batch_id)
        if batch is None:
            raise NotFound("batch not found")
        nodes, edges = uow.node_drafts.for_batch(batch_id), uow.edge_drafts.for_batch(batch_id)
        critiques = [a["critique"] for d in nodes for a in d.attempts if a["critique"]]
        critiques += [{"kind": "edge", "detail": a["critique"]} for e in edges for a in e.attempts if a["critique"]]
        batch.settle([d.state for d in nodes], [e.state for e in edges], critiques)
        uow.batches.save(batch)
