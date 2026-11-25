from kg.construction.domain.agent1_prompt import fits_budget
from kg.construction.domain.ports import Critic
from kg.construction.domain.repositories import ConstructionUnitOfWork
from kg.shared.errors import NotFound, Rejected


def propose_prompt(uow: ConstructionUnitOfWork, critic: Critic, batch_id: str) -> None:
    """C17 (on BatchSettled). With a Candidate pending, the batch stays Settled and is picked up later (case 40)."""
    with uow:
        batch = uow.batches.get(batch_id)
        if batch is None:
            raise NotFound("batch not found")
        if batch.state != "Settled":
            raise Rejected("batch not settled")
        prompt = uow.prompt.get()
    already = any(v.batch_id == batch_id for v in prompt.versions)  # crash between the two transactions below
    proposed, reason = already, "no critiques"
    if not already and batch.critiques:
        if prompt.candidate:
            raise Rejected("waiting for the current candidate to be resolved")
        text, rules = critic.propose_prompt(prompt.active.text, batch.critiques)
        if not fits_budget(text):
            text = critic.consolidate(text)  # A17
        if fits_budget(text):
            with uow:
                prompt = uow.prompt.get()
                prompt.propose(batch_id, text, rules)
                uow.prompt.save(prompt)
            proposed = True
        else:
            reason = "candidate over the token budget even after consolidation"
    with uow:
        batch = uow.batches.get(batch_id)
        batch.close(proposed, reason)
        uow.batches.save(batch)


def propose_next_waiting(uow: ConstructionUnitOfWork, critic: Critic) -> None:
    """On PromptVersionActivated / RolledBack: the oldest batch that waited gets its turn."""
    with uow:
        batch = uow.batches.oldest_settled()
    if batch is None:
        raise Rejected("no batch waiting")
    propose_prompt(uow, critic, batch.id)
