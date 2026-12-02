from kg.construction.domain.ports import Generator
from kg.construction.domain.repositories import ConstructionUnitOfWork
from kg.shared.errors import NotFound


def revise_edge_draft(uow: ConstructionUnitOfWork, intake, generator: Generator, edge_id: str) -> None:
    """C12 (P8)."""
    with uow:
        edge = uow.edge_drafts.get(edge_id)
        if edge is None:
            raise NotFound("edge draft not found")
        edge.check_revisable()
        batch = uow.batches.get(edge.batch_id)
        system_prompt = uow.prompt.get().get(batch.prompt_version).text
    passages = intake.passages(batch.document_id, batch.version_number, edge.scope or batch.passage_ids)
    reply = generator.revise_edge(system_prompt, {"source": edge.source, "type": edge.type, "target": edge.target,
                                                  "quote": edge.quote}, edge.attempts[-1]["critique"], passages)
    at = {p["position"]: p["id"] for p in passages}
    passage = reply.get("passage")
    with uow:
        edge = uow.edge_drafts.get(edge_id)
        edge.revise(str(reply.get("type", "")), bool(reply.get("reverse")), str(reply.get("quote") or ""),
                    at.get(passage) if isinstance(passage, int) else None)
        uow.edge_drafts.save(edge)
