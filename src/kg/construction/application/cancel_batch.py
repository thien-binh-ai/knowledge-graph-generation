from kg.construction.domain.edge_draft import TERMINAL
from kg.construction.domain.repositories import ConstructionUnitOfWork
from kg.shared.errors import Rejected


def cancel_batch(uow: ConstructionUnitOfWork, document_id: str) -> None:
    """C20 (P14, on DocumentDeleted): cancel the running batch, discard its open node drafts, drop its open edges."""
    with uow:
        batch = uow.batches.running_for(document_id)
        if batch is None:
            raise Rejected("no running batch")
        batch.cancel()
        uow.batches.save(batch)
    with uow:  # shortcut: all drafts of the batch in one transaction; they are new and nobody else writes them now
        for draft in uow.node_drafts.for_batch(batch.id):
            if draft.state in ("Generated", "Rejected", "HeldOut"):
                draft.cancel()
                uow.node_drafts.save(draft)
        for edge in uow.edge_drafts.for_batch(batch.id):
            if edge.state not in TERMINAL:
                edge.cancel()
                uow.edge_drafts.save(edge)
