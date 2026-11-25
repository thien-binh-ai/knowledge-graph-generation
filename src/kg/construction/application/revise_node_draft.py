from kg.construction.domain.ports import Generator
from kg.construction.domain.repositories import ConstructionUnitOfWork
from kg.shared.errors import NotFound


def revise_node_draft(uow: ConstructionUnitOfWork, intake, generator: Generator, draft_id: str) -> None:
    """C8 (P5). Same system prompt as the batch; the critique goes in the attempt input (case 19)."""
    with uow:
        draft = uow.node_drafts.get(draft_id)
        if draft is None:
            raise NotFound("draft not found")
        draft.check_revisable()
        batch = uow.batches.get(draft.batch_id)
        system_prompt = uow.prompt.get().get(batch.prompt_version).text
    passages = intake.passages(batch.document_id, batch.version_number, draft.scope or batch.passage_ids)
    candidate = generator.revise(system_prompt, draft.candidate, draft.attempts[-1]["critique"], passages)
    with uow:
        draft = uow.node_drafts.get(draft_id)
        draft.revise(candidate)
        uow.node_drafts.save(draft)
