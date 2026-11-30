from kg.construction.domain.ports import Critic
from kg.construction.domain.repositories import ConstructionUnitOfWork
from kg.shared.errors import NotFound


def verify_node_draft(uow: ConstructionUnitOfWork, critic: Critic, draft_id: str, attempt: int) -> None:
    """C7 (P4). Agent 2 retrieves the span and scores outside the transaction. A model outage raises before
    anything is stored, so the attempt is not consumed and the outbox retries (A15, case 17)."""
    with uow:
        draft = uow.node_drafts.get(draft_id)
    if draft is None:
        raise NotFound("draft not found")
    draft.check_verifiable(attempt)
    verification = critic.verify_node(draft.candidate, draft.document_id, draft.version_number, draft.scope)
    with uow:
        draft = uow.node_drafts.get(draft_id)
        draft.record_verification(attempt, verification)
        uow.node_drafts.save(draft)
