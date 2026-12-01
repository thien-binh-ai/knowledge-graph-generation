"""Rebuild the graph's communities and their summaries (on BatchSettled, or on request). A community whose members
and their facts did not change keeps its summary: only new or changed ones cost an LLM call."""

import hashlib
import json
import logging
from concurrent.futures import ThreadPoolExecutor

from kg.graph.domain.communities import Community, detect
from kg.graph.domain.ports import CommunityStore, CommunitySummariser
from kg.shared.ids import new_id

log = logging.getLogger("kg.graph.communities")
MAX_MEMBERS = 40  # members shown to the summariser; the largest by degree when a community is bigger
MAX_FACTS = 8  # facts per member shown to the summariser
PARALLEL = 4


def fingerprint(members: list[dict]) -> str:
    """Changes when a member joins, leaves, or one of its facts changes."""
    body = json.dumps(sorted((m["id"], sorted(m["facts"])) for m in members), ensure_ascii=False)
    return hashlib.sha256(body.encode()).hexdigest()


def build_communities(store: CommunityStore, summariser: CommunitySummariser, min_size: int = 2) -> dict:
    nodes, relations = store.snapshot()
    by_id = {n["id"]: n for n in nodes}
    groups = detect(list(by_id), [(s, t) for s, _, t in relations], min_size)
    kept = {c["fingerprint"]: c for c in store.existing()}
    plan = []
    for ids in groups:
        members = [by_id[i] for i in ids]
        plan.append((ids, members, fingerprint(members)))

    def summarise(item):
        ids, members, fp = item
        if fp in kept:
            return {**kept[fp], "node_ids": ids}
        inside = set(ids)
        degree = {i: 0 for i in ids}
        rels = [(s, t, g) for s, t, g in relations if s in inside and g in inside]
        for s, _, g in rels:
            degree[s] += 1
            degree[g] += 1
        shown = sorted(members, key=lambda m: -degree[m["id"]])[:MAX_MEMBERS]
        names = {m["name"] for m in shown}
        reply = summariser.summarise(
            [{"name": m["name"], "type": m["type"], "facts": m["facts"][:MAX_FACTS]} for m in shown],
            [{"source": by_id[s]["name"], "type": t, "target": by_id[g]["name"]} for s, t, g in rels
             if by_id[s]["name"] in names and by_id[g]["name"] in names])
        c = Community.summarised(new_id(), ids, reply, names)
        return {"id": c.id, "node_ids": c.node_ids, "fingerprint": fp, "title": c.title, "summary": c.summary,
                "findings": c.findings}

    with ThreadPoolExecutor(max_workers=PARALLEL) as pool:
        built = list(pool.map(summarise, plan))
    store.replace(built)
    reused = sum(1 for _, _, fp in plan if fp in kept)
    log.info("communities: %d (%d reused, %d summarised) over %d nodes", len(built), reused, len(built) - reused,
             len(nodes))
    return {"communities": len(built), "reused": reused, "summarised": len(built) - reused}
