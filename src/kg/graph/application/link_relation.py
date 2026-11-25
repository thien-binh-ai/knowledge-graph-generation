from kg.graph.domain.relation import Relation
from kg.graph.domain.repositories import GraphUnitOfWork
from kg.shared.errors import Rejected
from kg.shared.ids import new_id


def link_relation(uow: GraphUnitOfWork, event: dict) -> None:
    """C14 (P9, on EdgeDraftAccepted), under the graph lock. Ends resolve through find() (case 30)."""
    provenance = [{"document_id": event["document_id"], "version": event["version"], "passage_id": p,
                   "edge_draft_id": event["edge_id"]} for p in event["passage_ids"]]
    with uow:
        if uow.relations.committed(event["edge_id"]):
            raise Rejected("edge already linked")  # D6
        source, target = uow.nodes.find(event["source_node"]), uow.nodes.find(event["target_node"])
        for end in (source, target):
            if uow.nodes.get(end).state != "Active":
                raise Rejected("endpoint is not Active")
        rel = uow.relations.by_triple(source, event["type"], target)
        if rel:
            rel.add_provenance(provenance)  # case 34: no duplicate
        else:
            rel = Relation.link(new_id(), source, event["type"], target, provenance)
        uow.relations.save(rel)
        uow.relations.mark_committed(event["edge_id"], rel.id)
