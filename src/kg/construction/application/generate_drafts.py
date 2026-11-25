import logging

from kg.construction.application.settle_batch import settle_batch
from kg.construction.domain.edge_draft import EdgeDraft, endpoint
from kg.construction.domain.node_draft import NodeDraft
from kg.construction.domain.ports import Generator
from kg.construction.domain.repositories import ConstructionUnitOfWork
from kg.semantic.ports import Embedder
from kg.shared.errors import Rejected
from kg.shared.ids import new_id

log = logging.getLogger(__name__)


def generate_drafts(uow: ConstructionUnitOfWork, intake, graph, embedder: Embedder, generator: Generator,
                    batch_id: str) -> None:
    """C6 (on BatchStarted). Agent 1 runs outside the transaction; LLM down → raises → retried (A15)."""
    with uow:
        batch = uow.batches.get(batch_id)
        if batch is None or batch.state != "Running":
            raise Rejected("batch not running")
        if uow.node_drafts.for_batch(batch_id) or uow.edge_drafts.for_batch(batch_id):
            raise Rejected("drafts already generated")  # redelivery (D6)
        system_prompt = uow.prompt.get().get(batch.prompt_version).text
    passages = intake.passages(batch.document_id, batch.version_number, batch.passage_ids) if batch.passage_ids else []
    nodes, edges = [], []
    if passages:
        # shortcut: one probe vector for the whole scope; per-passage probes if Agent 1 misses existing nodes.
        probe = embedder.embed([" ".join(p["text"] for p in passages)])[0]
        existing = graph.nearest_active_roots(probe, 20)
        nodes, edges = generator.generate(system_prompt, passages, [{k: n[k] for k in ("id", "name", "type")} for n in existing])
    else:
        existing = []

    with uow:
        keys = {}
        for n in nodes:
            d = NodeDraft.generate(new_id(), batch_id, batch.document_id, batch.version_number, n)
            uow.node_drafts.save(d)
            keys[n.get("key", n.get("name"))] = d.id
        known = {n["id"] for n in existing}

        def end(ref: str):
            if ref in keys:
                return endpoint(draft_id=keys[ref])
            if ref.startswith("node:") and ref[5:] in known:
                return endpoint(node_id=ref[5:])
            return None

        for e in edges:
            source, target = end(e["source"]), end(e["target"])
            if source is None or target is None or source == target:
                log.warning("batch %s: edge %s dropped, unknown or identical ends", batch_id, e)
                continue
            uow.edge_drafts.save(EdgeDraft.propose(new_id(), batch_id, batch.document_id, batch.version_number,
                                                   source, target, e["type"]))
    if not nodes:
        settle_batch(uow, batch_id)  # 0 drafts → settles at once (C6 quantity)
