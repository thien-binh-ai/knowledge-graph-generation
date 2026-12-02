from kg.construction.domain.repositories import ConstructionUnitOfWork
from kg.shared.errors import NotFound, Rejected


def settle_batch(uow: ConstructionUnitOfWork, batch_id: str) -> None:
    """C16 (P11), tried whenever a draft of the batch reaches a terminal state; rejected while drafts are open.

    Every draft tries, and all but the last find drafts still open. That case is answered by an existence check:
    loading every draft of the batch (with all its attempts) just to learn one is open took 50-230 ms a try,
    hundreds of times per batch. The drafts are loaded only for the try that can settle."""
    with uow:
        batch = uow.batches.get(batch_id)
        if batch is None:
            raise NotFound("batch not found")
        if batch.state == "Running" and (uow.node_drafts.any_open(batch_id) or uow.edge_drafts.any_open(batch_id)):
            raise Rejected("drafts open")  # what batch.settle() answers for the same state
        nodes, edges = uow.node_drafts.for_batch(batch_id), uow.edge_drafts.for_batch(batch_id)
        critiques = [a["critique"] for d in nodes for a in d.attempts if a["critique"]]
        critiques += [{"kind": "edge", "detail": a["critique"]} for e in edges for a in e.attempts if a["critique"]]
        batch.settle([d.state for d in nodes], [e.state for e in edges], critiques)
        uow.batches.save(batch)
