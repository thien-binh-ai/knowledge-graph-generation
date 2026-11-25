from kg.construction.domain.ports import Critic
from kg.construction.domain.repositories import ConstructionUnitOfWork
from kg.shared.errors import NotFound, Rejected


def endpoints_committed(uow: ConstructionUnitOfWork, draft_id: str, node_id: str) -> None:
    """P7 (on NodeCreated / FactsAbsorbed / NodeRevived for a draft): edges waiting on it may become Ready."""
    with uow:
        for edge in uow.edge_drafts.with_endpoint(draft_id):
            if edge.state == "Proposed":
                edge.endpoint_committed(draft_id, node_id)
                uow.edge_drafts.save(edge)


def endpoint_discarded(uow: ConstructionUnitOfWork, draft_id: str) -> None:
    """P7 (on NodeDraftDiscarded): edges to it are Dropped (cases 22, 33)."""
    with uow:
        for edge in uow.edge_drafts.with_endpoint(draft_id):
            if edge.state not in ("Accepted", "Dropped"):
                edge.endpoint_discarded()
                uow.edge_drafts.save(edge)


def verify_edge_draft(uow: ConstructionUnitOfWork, graph, critic: Critic, edge_id: str, attempt: int) -> None:
    """C11. Agent 2's LLM critique against a span it retrieves itself; no BERTScore (§5.4)."""
    with uow:
        edge = uow.edge_drafts.get(edge_id)
    if edge is None:
        raise NotFound("edge draft not found")
    edge.check_verifiable(attempt)
    source, target = graph.get_root(edge.source["node_id"]), graph.get_root(edge.target["node_id"])
    if source is None or target is None:
        raise Rejected("endpoint node missing")
    span, supported, critique = critic.verify_edge(source, edge.type, target, edge.document_id, edge.version_number)
    with uow:
        edge = uow.edge_drafts.get(edge_id)
        edge.record_verdict(attempt, span, supported, critique)
        uow.edge_drafts.save(edge)
