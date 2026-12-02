from kg.construction.domain.ports import Critic
from kg.construction.domain.repositories import ConstructionUnitOfWork
from kg.shared.errors import NotFound


def verify_node_draft(uow: ConstructionUnitOfWork, critic: Critic, draft_id: str, attempt: int, graph=None) -> None:
    """C7 (P4). Agent 2 retrieves the span and scores outside the transaction. A model outage raises before
    anything is stored, so the attempt is not consumed and the outbox retries (A15, case 17).

    With `graph`, a draft whose name and type match an Active node is already known: Agent 2 is skipped and
    the draft is accepted into that node (a cache, so a re-uploaded concept costs no LLM call)."""
    with uow:
        draft = uow.node_drafts.get(draft_id)
    if draft is None:
        raise NotFound("draft not found")
    draft.check_verifiable(attempt)
    known = graph.active_by_name(draft.candidate["name"], draft.candidate["type"]) if graph and draft.scope else None
    verification = None if known else critic.verify_node(draft.candidate, draft.document_id, draft.version_number,
                                                         draft.scope)
    with uow:
        draft = uow.node_drafts.get(draft_id)
        if known:
            draft.accept_known(attempt, known)
        else:
            draft.record_verification(attempt, verification)
        uow.node_drafts.save(draft)
