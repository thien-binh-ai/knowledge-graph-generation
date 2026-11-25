from kg.construction.domain.repositories import ConstructionUnitOfWork
from kg.shared.errors import NotFound


def approve_held_out(uow: ConstructionUnitOfWork, draft_id: str, reviewer: str, edits: dict | None = None) -> None:
    """C9. Two reviewers at once: the optimistic lock lets the first win (case 24)."""
    with uow:
        draft = uow.node_drafts.get(draft_id)
        if draft is None:
            raise NotFound("draft not found")
        draft.approve(reviewer, edits)
        uow.node_drafts.save(draft)


def discard_held_out(uow: ConstructionUnitOfWork, draft_id: str, reviewer: str) -> None:
    """C10. Edges to the draft are dropped by P7 on NodeDraftDiscarded."""
    with uow:
        draft = uow.node_drafts.get(draft_id)
        if draft is None:
            raise NotFound("draft not found")
        draft.discard(reviewer)
        uow.node_drafts.save(draft)
