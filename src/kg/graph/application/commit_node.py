from collections.abc import Callable

from kg.shared import abbreviations, table_context
from kg.shared.table_context import TABLES
from kg.graph.domain.knowledge_node import KnowledgeNode, facts_from
from kg.graph.domain.ports import SameNodeJudge
from kg.graph.domain.repositories import GraphUnitOfWork
from kg.semantic.ports import Embedder
from kg.shared import settings
from kg.shared.errors import Rejected
from kg.shared.events import DomainEvent
from kg.shared.ids import new_id


def commit_node(uow: GraphUnitOfWork, embedder: Embedder, judge: SameNodeJudge, event: dict,
                document_text: Callable[[str, int], list[str]] | None = None) -> str:
    """C13 (P6, on NodeDraftAccepted / NodeDraftHumanApproved), under the graph lock (D5).

    Roots at cosine ≥ 0.85 are confirmed one by one by the LLM (A4). No confirmed root → NodeCreated.
    Otherwise the draft joins the highest-cosine confirmed root (reviving it if Retired, A10), and any
    other confirmed Active root is merged into it: they are all the same concept (union).
    """
    facts = facts_from(event["facts"], event["document_id"], event["version"], event["passage_ids"])
    if event.get("known_node_id"):  # the draft matched an Active node by name and type: join it, no judge call
        root = _join_known(uow, embedder, event, facts)
        if root is not None:
            return root
    candidate = {k: event[k] for k in ("name", "type", "facts", "keywords", "invariants")}
    probe = embedder.embed([f"{event['name']}: " + " ".join(event["facts"])])[0]
    # The judge's LLM calls run with no lock held, so commits of different drafts judge in parallel. The writes
    # take the graph lock and read the candidates again; when the graph changed in the meantime (a candidate
    # appeared or changed), the new ones are judged outside the lock and the write is tried again. An LLM call
    # is never made while the lock is held, or every other commit would wait on it (A9 holds for the writes).
    judged: dict[str, tuple[bool, str, int]] = {}
    for _ in range(COMMIT_RETRIES):
        with uow.reading() as reader:
            if reader.nodes.committed(event["draft_id"]):
                raise Rejected("draft already committed")  # D6
            seen = [n for n, _ in reader.nodes.similar(probe, settings.MERGE_MIN_COSINE, event["name"])]
        fresh = [n for n in seen if not _fresh(judged, n)]
        judged.update(_judge(judge, candidate, fresh, _terms(document_text, event, candidate, fresh)))
        root = _write(uow, embedder, event, facts, probe, judged)
        if root is not None:
            return root
    raise RuntimeError("the graph kept changing while this draft was judged")  # the outbox retries the event


COMMIT_RETRIES = 5


def _join_known(uow, embedder, event, facts) -> str | None:
    """Absorb the draft into the node it matched by name (or that node's root, if it was merged since).
    None when that root is no longer Active: the draft then goes through the judge like any other."""
    with uow:
        if uow.nodes.committed(event["draft_id"]):
            raise Rejected("draft already committed")  # D6
        root = uow.nodes.get(uow.nodes.find(event["known_node_id"]))
        if root is None or root.state != "Active":
            return None
        if facts:
            root.absorb(event["draft_id"], event["name"], facts, event["keywords"], event["invariants"],
                        event["verification"])
            root.embedding, root.facts_embedding = embedder.embed([root.embedding_text(), root.facts_text()])
        else:  # a mention: absorb() rejects an empty draft, which left it uncommitted and its edges Proposed
            root.absorb_mention(event["draft_id"], event["name"], event["keywords"], event["invariants"])
        uow.nodes.save(root)
        uow.nodes.mark_committed(event["draft_id"], root.id)
        return root.id


def _fresh(judged: dict, n: KnowledgeNode) -> bool:
    return n.id in judged and judged[n.id][2] == n.version


def _write(uow, embedder, event, facts, probe, judged) -> str | None:
    """The graph writes under the lock; None when a candidate is not judged at its current version."""
    with uow:
        if uow.nodes.committed(event["draft_id"]):
            raise Rejected("draft already committed")  # D6
        similar = [n for n, _ in uow.nodes.similar(probe, settings.MERGE_MIN_COSINE, event["name"])]  # nearest first
        if not all(_fresh(judged, n) for n in similar):
            return None
        verdicts = [judged[n.id][0] for n in similar]
        confirmed = [n for n, ok in zip(similar, verdicts) if ok]
        decided = [{"node_id": n.id, "name": n.name, "same": judged[n.id][0], "why": judged[n.id][1]}
                   for n in similar]
        if not confirmed:
            root = KnowledgeNode.create(new_id(), event["draft_id"], event["name"], event["type"], facts,
                                        event["keywords"], event["invariants"], event["verification"])
            root.embedding = probe
            root.facts_embedding = embedder.embed([root.facts_text()])[0]  # mapping reads it instead of embedding
            _judged(root, event, decided)
            uow.nodes.save(root)
        else:
            root, others = confirmed[0], [n for n in confirmed[1:] if n.state == "Active"]
            root.absorb(event["draft_id"], event["name"], facts, event["keywords"], event["invariants"],
                        event["verification"])
            for other in others:
                other.merge_into(root)  # NodesMerged → P10 reconciles their relations
            root.embedding, root.facts_embedding = embedder.embed([root.embedding_text(), root.facts_text()])  # P10
            _judged(root, event, decided)
            for n in [root, *others]:
                uow.nodes.save(n)
        uow.nodes.mark_committed(event["draft_id"], root.id)
        return root.id


def _terms(document_text, event: dict, candidate: dict, nodes: list[KnowledgeNode]) -> dict:
    """What the judge reads from the documents themselves: the abbreviations the draft's document defines that
    occur in the entries, and, for entries whose facts are table rows, the sentence that introduces each table
    (TABLES: {"A" or node id: [lead-in, ...]})."""
    if document_text is None or not nodes:
        return {}
    passages = document_text(event["document_id"], event["version"])
    texts = [candidate["name"], *candidate["facts"], *(n.name for n in nodes), *(f["text"] for n in nodes for f in n.facts)]
    terms: dict = abbreviations.used(texts, abbreviations.defined([p["text"] for p in passages]))
    docs = {(event["document_id"], event["version"]): table_context.lead_ins(passages)}

    def leads_of(document_id: str, version: int) -> dict[str, str]:
        if (document_id, version) not in docs:
            docs[(document_id, version)] = table_context.lead_ins(document_text(document_id, version))
        return docs[(document_id, version)]
    own = docs[(event["document_id"], event["version"])]
    tables = {"A": sorted({own[p] for p in event["passage_ids"] if p in own})}
    for n in nodes:  # each fact's lead-in is read in the document that fact comes from
        found = {leads_of(p["document_id"], p["version"]).get(p["passage_id"]) for f in n.facts for p in f["provenance"]}
        found.discard(None)
        if found:
            tables[n.id] = sorted(found)
    if any(tables.values()):
        terms[TABLES] = {k: v for k, v in tables.items() if v}
    return terms


def _judge(judge: SameNodeJudge, candidate: dict, nodes: list[KnowledgeNode],
           terms: dict[str, str] | None = None) -> dict[str, tuple[bool, str, int]]:
    """{node id: (same, why, the node version judged)}; none when there is nothing to judge."""
    if not nodes:
        return {}
    if hasattr(judge, "decide"):  # verdicts and reasons of this call, safe when lanes share one judge
        verdicts, reasons = judge.decide(candidate, nodes, terms)
    else:
        verdicts, reasons = (judge.matches(candidate, nodes, terms) if terms else judge.matches(candidate, nodes)), []
    reasons = list(reasons) or [""] * len(nodes)
    return {n.id: (ok, why, n.version) for n, ok, why in zip(nodes, verdicts, reasons)}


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
