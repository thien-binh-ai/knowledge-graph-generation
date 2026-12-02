from datetime import datetime, timezone

from kg.construction.domain import edge_checks
from kg.shared import abbreviations
from kg.construction.domain.edge_draft import TERMINAL, EdgeDraft
from kg.construction.domain.edge_review import ReviewTools, review
from kg.construction.domain.ports import Critic, Generator
from kg.construction.domain.repositories import ConstructionUnitOfWork
from kg.shared import settings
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
            if edge.state not in TERMINAL:
                edge.endpoint_discarded()
                uow.edge_drafts.save(edge)


def window(position: int) -> tuple[int, int]:
    """Passage positions of the provenance page ±1 page. shortcut: a page is PAGE_PASSAGES consecutive passages,
    passages store no PDF page; store the page at parse time if windows must follow real page breaks."""
    page, size = position // settings.PAGE_PASSAGES, settings.PAGE_PASSAGES
    return max(0, (page - 1) * size), (page + 2) * size - 1


def _keys(end: dict) -> frozenset:
    return frozenset(i for i in (end.get("draft_id"), end.get("node_id")) if i)


def _links(others: list[EdgeDraft], graph, ends: list[str]) -> list[edge_checks.Link]:
    """Relations around the ends: the batch's other live edges, and the committed relations of the ends."""
    out = [(_keys(e.source), e.type, _keys(e.target)) for e in others if e.state != "Dropped"]
    for n in ends:
        for r in graph.relations_of(n):
            a, b = frozenset({n}), frozenset({r["node_id"]})
            out.append((a, r["type"], b) if r["direction"] == "out" else (b, r["type"], a))
    return out


def _block(edge: EdgeDraft, batch_edges: list[EdgeDraft]) -> list[EdgeDraft]:
    """This edge and the other Ready edges proposed from the same passages that no other handler has claimed."""
    def free(e: EdgeDraft) -> bool:
        return e.attempts[-1].get("claim", {"by": edge.id})["by"] == edge.id
    return [e for e in batch_edges if e.id == edge.id or (e.state == "Ready" and e.scope == edge.scope and free(e))]


def verify_edge_draft(uow: ConstructionUnitOfWork, graph, intake, critic: Critic, edge_id: str, attempt: int) -> None:
    """C11. Phase 6 (ends follow merges), phase 2 (structural checks, no LLM), phase 3 (Agent 2, one call for the
    Ready edges of the same passage block), phase 4 (quote check) → accept, or flag for review (phase 5)."""
    with uow:
        edge = uow.edge_drafts.get(edge_id)
        if edge is None:
            raise NotFound("edge draft not found")
        edge.check_verifiable(attempt)
        claim = edge.attempts[-1].get("claim")
        if claim and claim["by"] != edge.id:
            raise Rejected("checked together with another edge of its passage block")
        batch_edges = uow.edge_drafts.for_batch(edge.batch_id)
    passages = intake.passages(edge.document_id, edge.version_number)
    by_id = {p["id"]: p for p in passages}
    by_pos = {p["position"]: p for p in passages}

    block = _block(edge, batch_edges)
    nodes: dict[str, dict] = {}  # by the committed id and by its current root: resolve_ends below moves ends to the root
    for e in block:
        for end in (e.source, e.target):
            node = graph.get_root(end["node_id"])
            if node is None:
                raise Rejected("endpoint node missing")
            nodes[end["node_id"]] = nodes[node["id"]] = node
    now = datetime.now(timezone.utc).isoformat()
    checked, structural = [], []
    for e in block:
        src, tgt = nodes[e.source["node_id"]], nodes[e.target["node_id"]]
        before = (_keys(e.source), _keys(e.target))
        e.resolve_ends(src["id"], tgt["id"])
        ends = (before[0] | _keys(e.source), before[1] | _keys(e.target))
        problem = edge_checks.structural_problem(
            e.type, src, tgt, e.quote, by_id.get(e.passage_id), ends,
            _links([x for x in batch_edges if x.id != e.id], graph, [src["id"], tgt["id"]]))
        (structural if problem else checked).append((e, problem))
    try:
        with uow:
            for e, problem in structural:
                fresh = uow.edge_drafts.get(e.id)
                fresh.resolve_ends(e.source["node_id"], e.target["node_id"])
                fresh.reject_structure(len(fresh.attempts), *problem)
                uow.edge_drafts.save(fresh)
            for e, _ in checked:
                fresh = uow.edge_drafts.get(e.id)
                fresh.claim(len(fresh.attempts), edge.id, now)
                uow.edge_drafts.save(fresh)
    except Rejected as lost:
        # another handler claimed part of the block first; the outbox skips Rejected, so retry by raising
        raise RuntimeError(f"edge block claim lost a race, retrying: {lost}") from lost
    if not checked:
        return

    windows = {e.id: window(by_id[e.passage_id]["position"]) for e, _ in checked}
    evidence: dict[int, dict] = {}
    for e, _ in checked:
        lo, hi = windows[e.id]
        allowed = [p for p in passages if lo <= p["position"] <= hi]
        evidence.update({p["position"]: p for p in critic.evidence(nodes[e.source["node_id"]],
                                                                   nodes[e.target["node_id"]], allowed)})
        evidence[by_id[e.passage_id]["position"]] = by_id[e.passage_id]  # the generator's own passage
    terms = abbreviations.defined([p["text"] for p in passages])  # the document's own abbreviations
    relations = [{"id": e.id, "source": nodes[e.source["node_id"]]["name"], "type": e.type,
                  "target": nodes[e.target["node_id"]]["name"], "quote": e.quote,
                  "passage": by_id[e.passage_id]["position"]} for e, _ in checked]
    verdicts = critic.check_edges(relations, [evidence[k] for k in sorted(evidence)])

    with uow:
        for e, _ in checked:
            fresh = uow.edge_drafts.get(e.id)
            fresh.resolve_ends(e.source["node_id"], e.target["node_id"])
            src, tgt = nodes[e.source["node_id"]], nodes[e.target["node_id"]]
            v = verdicts.get(e.id) or {"verdict": "reject", "fix": "no_evidence", "fix_detail": "no verdict given"}
            cited = by_pos.get(v.get("passage")) if isinstance(v.get("passage"), int) else None
            detail = {"critic": v, "evidence": sorted(evidence), "batch": len(checked)}
            if v.get("verdict") != "accept":
                reason = f"critic rejected: {v.get('fix', '')} {v.get('fix_detail', '')}".strip()
                fresh.flag(len(fresh.attempts), [reason], **detail)
            else:
                merged = graph.was_merged(src["id"]) or graph.was_merged(tgt["id"])
                flags = edge_checks.quote_flags(v, cited, windows[e.id], src, tgt, fresh.type, merged,
                                                settings.REVIEW_HIGH_RISK, terms, settings.REVIEW_UNNAMED)
                if flags:
                    fresh.flag(len(fresh.attempts), flags, **detail)
                else:
                    fresh.record_verdict(len(fresh.attempts), {"passage_ids": [cited["id"]], "text": cited["text"]},
                                         True, None, **detail)
            uow.edge_drafts.save(fresh)


class _GraphView:
    def __init__(self, graph):
        self._graph = graph

    def get_node(self, node_id: str):
        node = self._graph.get_root(node_id)
        return {k: node.get(k) for k in ("id", "name", "type", "aliases", "facts")} if node else {"error": "no such node"}

    def neighbors(self, node_id: str):
        return self._graph.relations_of(node_id)


def review_edge_draft(uow: ConstructionUnitOfWork, graph, intake, embedder, critic: Critic, generator: Generator,
                      edge_id: str, attempt: int) -> None:
    """Phase 5 (on EdgeDraftFlagged): the debate, then accept, drop or NeedsReview with the full history."""
    with uow:
        edge = uow.edge_drafts.get(edge_id)
        if edge is None:
            raise NotFound("edge draft not found")
        edge.check_reviewable(attempt)
    passages = intake.passages(edge.document_id, edge.version_number)
    by_id = {p["id"]: p for p in passages}
    by_pos = {p["position"]: p for p in passages}

    def search(query: str, k: int) -> list[dict]:
        return intake.search_passages(edge.document_id, edge.version_number, embedder.embed([query])[0], k)

    tools = ReviewTools(passages, window(by_id[edge.passage_id]["position"]), settings.PAGE_PASSAGES, search,
                        _GraphView(graph), settings.REVIEW_TOOL_CALLS)
    last = edge.attempts[-1]
    src, tgt = graph.get_root(edge.source["node_id"]), graph.get_root(edge.target["node_id"])
    relation = {"id": edge.id, "source": {"id": src["id"], "name": src["name"]}, "type": edge.type,
                "target": {"id": tgt["id"], "name": tgt["name"]}, "quote": edge.quote,
                "passage": by_id[edge.passage_id]["position"], "doubts": last.get("flags", [])}
    outcome, history = review(relation, last.get("critic") or {}, set(last.get("evidence", [])), generator, critic,
                              tools, settings.REVIEW_ROUNDS,
                              lambda pos: {"passage_ids": [by_pos[pos]["id"]], "text": by_pos[pos]["text"]},
                              settings.REVIEW_PRELOAD)
    with uow:
        edge = uow.edge_drafts.get(edge_id)
        edge.record_review(attempt, outcome, review=history, widen_search=tools.log)
        uow.edge_drafts.save(edge)
