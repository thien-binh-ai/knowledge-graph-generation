from kg.graph.domain.knowledge_node import KnowledgeNode, facts_from
from kg.graph.domain.ports import SameNodeJudge
from kg.graph.domain.repositories import GraphUnitOfWork
from kg.semantic.ports import Embedder
from kg.shared import settings
from kg.shared.errors import Rejected
from kg.shared.events import DomainEvent
from kg.shared.ids import new_id


def commit_node(uow: GraphUnitOfWork, embedder: Embedder, judge: SameNodeJudge, event: dict) -> str:
    """C13 (P6, on NodeDraftAccepted / NodeDraftHumanApproved), under the graph lock (D5).

    Roots at cosine ≥ 0.85 are confirmed one by one by the LLM (A4). No confirmed root → NodeCreated.
    Otherwise the draft joins the highest-cosine confirmed root (reviving it if Retired, A10), and any
    other confirmed Active root is merged into it: they are all the same concept (union).
    """
    facts = facts_from(event["facts"], event["document_id"], event["version"], event["passage_ids"])
    candidate = {k: event[k] for k in ("name", "type", "facts", "keywords", "invariants")}
    probe = embedder.embed([f"{event['name']}: " + " ".join(event["facts"])])[0]
    with uow:
        if uow.nodes.committed(event["draft_id"]):
            raise Rejected("draft already committed")  # D6
        # shortcut: the judge's LLM call runs inside the graph lock; serialised anyway (A9), move out if commits queue up.
        similar = [n for n, _ in uow.nodes.similar(probe, settings.MERGE_MIN_COSINE, event["name"])]  # nearest first
        verdicts = judge.matches(candidate, similar) if similar else []
        confirmed = [n for n, ok in zip(similar, verdicts) if ok]
        reasons = list(getattr(judge, "last_reasons", None) or []) or [""] * len(similar)
        decided = [{"node_id": n.id, "name": n.name, "same": ok, "why": w}
                   for n, ok, w in zip(similar, verdicts, reasons)]
        if not confirmed:
            root = KnowledgeNode.create(new_id(), event["draft_id"], event["name"], event["type"], facts,
                                        event["keywords"], event["invariants"], event["verification"])
            root.embedding = probe
            _judged(root, event, decided)
            uow.nodes.save(root)
        else:
            root, others = confirmed[0], [n for n in confirmed[1:] if n.state == "Active"]
            root.absorb(event["draft_id"], event["name"], facts, event["keywords"], event["invariants"],
                        event["verification"])
            for other in others:
                other.merge_into(root)  # NodesMerged → P10 reconciles their relations
            root.embedding = embedder.embed([root.embedding_text()])[0]  # P10: re-embed the root
            _judged(root, event, decided)
            for n in [root, *others]:
                uow.nodes.save(n)
        uow.nodes.mark_committed(event["draft_id"], root.id)
        return root.id


def _judged(root: KnowledgeNode, event: dict, decided: list[dict]) -> None:
    """Why each near node was or was not merged; written to the outbox with the root (D2), no handler."""
    if decided:
        root.events.append(DomainEvent("JudgeDecided", {"draft_id": event["draft_id"], "name": event["name"],
                                                         "node_id": root.id, "candidates": decided}))


def reconcile_relations(uow: GraphUnitOfWork, absorbed_id: str, root_id: str) -> None:
    """P10 (on NodesMerged): relations follow the merge. A self-loop is retired (case 35); a duplicate triple
    keeps one relation, which gains the other's provenance."""
    with uow:
        for rel in uow.relations.touching([absorbed_id]):
            source, target = uow.nodes.find(rel.source), uow.nodes.find(rel.target)
            twin = uow.relations.by_triple(source, rel.type, target)
            if source != target and twin and twin.state == "Active" and twin.id != rel.id:
                rel.retire_as_duplicate_of(twin)
                uow.relations.save(rel)  # retire first, so the unique index on Active triples holds
                uow.relations.save(twin)
            else:
                rel.endpoints_merged(source, target)
                uow.relations.save(rel)
