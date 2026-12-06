import logging
from concurrent.futures import ThreadPoolExecutor
from uuid import UUID

from kg.construction.application.settle_batch import settle_batch
from kg.construction.domain.edge_draft import EdgeDraft, endpoint
from kg.construction.domain.node_draft import NodeDraft
from kg.construction.domain.ports import Generator
from kg.construction.domain.repositories import ConstructionUnitOfWork
from kg.semantic.ports import Embedder
from kg.shared import settings
from kg.shared.errors import Rejected
from kg.shared.ids import new_id

log = logging.getLogger(__name__)


def _is_uuid(ref: str) -> bool:
    try:
        UUID(ref)
        return True
    except ValueError:
        return False


def generate_drafts(uow: ConstructionUnitOfWork, intake, graph, embedder: Embedder, generator: Generator,
                    batch_id: str) -> None:
    """C6 (on BatchStarted). Agent 1 runs outside the transaction; LLM down → raises → retried (A15).

    The scope is drafted chunk by chunk: one reply cannot cover a long document. Each chunk sees the
    existing graph roots near it and the drafts of the first chunk, so it can link to them instead of
    drafting the same concept twice; chunks after the first run in parallel (KG_GENERATE_PARALLEL).
    All drafts are saved in one transaction at the end.
    """
    with uow:
        batch = uow.batches.get(batch_id)
        if batch is None or batch.state != "Running":
            raise Rejected("batch not running")
        if uow.node_drafts.for_batch(batch_id) or uow.edge_drafts.for_batch(batch_id):
            raise Rejected("drafts already generated")  # redelivery (D6)
        system_prompt = uow.prompt.get().get(batch.prompt_version).text
    passages = intake.passages(batch.document_id, batch.version_number, batch.passage_ids) if batch.passage_ids else []

    nodes: dict[str, tuple[dict, list[str]]] = {}  # global key → (candidate, chunk passage ids)
    edges: list[tuple[dict, list[str]]] = []
    known_roots: set[str] = set()
    size = settings.GENERATE_CHUNK
    chunks = [(start, passages[start:start + size]) for start in range(0, len(passages), size)]
    vectors = embedder.embed([" ".join(p["text"] for p in chunk) for _, chunk in chunks]) if chunks else []
    roots_of = [graph.nearest_active_roots(v, 20) for v in vectors]

    def running() -> bool:  # the document may be deleted while this long call runs (P14 cancels the batch)
        with uow:
            b = uow.batches.get(batch_id)
        return b is not None and b.state == "Running"

    def draft(i: int, earlier: list[dict]):
        roots = [{k: r[k] for k in ("id", "name", "type")} for r in roots_of[i]]
        return generator.generate(system_prompt, chunks[i][1], roots + earlier)

    # The first chunk runs alone; the others then run in parallel and all see its drafts. A later chunk no
    # longer sees the drafts of its parallel siblings: the merge judge joins duplicates they draft at commit.
    first = draft(0, []) if chunks else ([], [])
    rest: list = []
    if len(chunks) > 1:
        if not running():  # checked on this thread only: the pool threads must not share the unit of work
            raise Rejected("batch cancelled")  # skip the remaining LLM calls
        seen = [{"id": f"c0:{n.get('key', n.get('name'))}", "name": n["name"], "type": n["type"]} for n in first[0]]
        with ThreadPoolExecutor(max_workers=settings.GENERATE_PARALLEL) as pool:
            rest = list(pool.map(lambda i: draft(i, seen), range(1, len(chunks))))
    for (start, chunk), roots, (drafted, linked) in zip(chunks, roots_of, [first, *rest]):
        scope = [p["id"] for p in chunk]
        known_roots |= {r["id"] for r in roots}
        local = {}
        for n in drafted:
            key = f"c{start}:{n.get('key', n.get('name'))}"
            local[str(n.get("key", n.get("name")))] = key
            nodes[key] = (n, scope)
        at = {p["position"]: p["id"] for p in chunk}
        for e in linked:
            e = {**e, "source": local.get(e["source"], e["source"]), "target": local.get(e["target"], e["target"]),
                 "passage_id": at.get(e.get("passage")) if isinstance(e.get("passage"), int) else None}
            edges.append((e, scope))

    with uow:
        current = uow.batches.get(batch_id)
        if current is None or current.state != "Running":
            raise Rejected("batch cancelled")  # drafts saved now would keep running after the cancel
        draft_ids = {}
        for key, (candidate, scope) in nodes.items():
            d = NodeDraft.generate(new_id(), batch_id, batch.document_id, batch.version_number, candidate, scope)
            uow.node_drafts.save(d)
            draft_ids[key] = d.id

        def end(ref: str):
            ref = ref[5:] if ref.startswith("node:") else ref
            if ref in draft_ids:
                return endpoint(draft_id=draft_ids[ref])
            if ref in known_roots:
                return endpoint(node_id=ref)
            found = graph.get_root(ref) if _is_uuid(ref) else None  # a node the harness agent looked up itself
            if found:
                return endpoint(node_id=found["id"])
            return None

        for e, scope in edges:
            source, target = end(e["source"]), end(e["target"])
            if source is None or target is None or source == target:
                log.warning("batch %s: edge %s dropped, unknown or identical ends", batch_id, e)
                continue
            uow.edge_drafts.save(EdgeDraft.propose(new_id(), batch_id, batch.document_id, batch.version_number,
                                                   source, target, e["type"], scope, str(e.get("quote") or ""),
                                                   e["passage_id"]))
    if not nodes:
        settle_batch(uow, batch_id)  # 0 drafts → settles at once (C6 quantity)
