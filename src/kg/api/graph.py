from uuid import UUID
from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import text

from kg.api.auth import require_admin
from kg.shared.errors import NotFound

router = APIRouter(prefix="/graph", dependencies=[Depends(require_admin)])


def _format_node_trace(draft_state: str | None, draft_data: dict | None, verification: str, draft_id: str | None) -> dict:
    if not draft_data:
        return {
            "decision": "Committed",
            "decision_by": verification,
            "draft_id": draft_id,
            "attempts_count": 1,
            "precision": 1.0,
            "recall": 1.0,
            "evidence_span": None,
            "critique": None,
        }

    attempts = draft_data.get("attempts", [])
    last_att = attempts[-1] if attempts else {}
    span_info = last_att.get("span")
    evidence_text = span_info.get("text") if isinstance(span_info, dict) else span_info

    return {
        "decision": draft_state or "Accepted",
        "decision_by": "Curator (Human)" if verification == "human" else "Verifier (Agent 2)",
        "draft_id": draft_id,
        "attempts_count": len(attempts),
        "precision": last_att.get("p"),
        "recall": last_att.get("r"),
        "evidence_span": evidence_text,
        "critique": last_att.get("critique"),
        "history": [
            {
                "attempt": a.get("number", i + 1),
                "p": a.get("p"),
                "r": a.get("r"),
                "critique": a.get("critique"),
                "span": a.get("span", {}).get("text") if isinstance(a.get("span"), dict) else a.get("span"),
            }
            for i, a in enumerate(attempts)
        ],
    }


MAX_PAGE = 5000  # rows per page; a client wanting more follows next_cursor
NEIGHBOR_CAP = 2000  # nodes one neighborhood call may return, however dense the graph around the centre


def _full_node(r, data: dict) -> dict:
    """Everything the detail panel shows; only the detail endpoints return it."""
    return {
        "id": str(r.id), "state": r.state, "verification": r.verification,
        "merged_into": str(r.merged_into) if r.merged_into else None,
        "name": data.get("name", "Unnamed"), "type": data.get("type", "Entity"),
        "aliases": data.get("aliases", []), "keywords": data.get("keywords", []),
        "invariants": data.get("invariants", []),
        "facts": [f.get("text", f) if isinstance(f, dict) else f for f in data.get("facts", [])],
        "is_draft": False,
    }


def _draft_node(d) -> dict | None:
    attempts = d.data.get("attempts", [])
    candidate = attempts[-1].get("candidate", {}) if attempts else {}
    if not candidate.get("name"):
        return None
    return {
        "id": str(d.id), "state": f"Draft ({d.state})", "verification": "agent-draft", "merged_into": None,
        "name": candidate["name"], "type": candidate.get("type", "Entity"),
        "aliases": candidate.get("aliases", []), "keywords": candidate.get("keywords", []),
        "invariants": candidate.get("invariants", []),
        "facts": [f.get("text", f) if isinstance(f, dict) else f for f in candidate.get("facts", [])],
        "is_draft": True, "trace": _format_node_trace(d.state, d.data, "agent-draft", str(d.id)),
    }


@router.get("/nodes")
def list_nodes(
    request: Request,
    state: str = Query("Active", pattern="^(Active|Merged|Retired|all)$"),
    include_drafts: bool = Query(True),
    limit: int = Query(100, ge=1, le=MAX_PAGE),
    after: UUID | None = Query(None, description="cursor: the next_cursor of the previous page"),
    detail: bool = Query(True, description="false: id, name, type and state only, for graph views"),
) -> dict:
    """One page of nodes, oldest first, by an index on (state, id); `total` counts every matching node, not the
    page. With detail=false a row is ~100 bytes instead of ~2 KB (facts and trace come from /nodes/{id})."""
    with request.app.state.engine.connect() as conn:
        where = ["true"] if state == "all" else ["n.state = :state"]
        params: dict = {"limit": limit, "state": state}
        if after:
            where.append("n.id > :after")
            params["after"] = after
        cond = " and ".join(where)
        total = conn.execute(text(f"select count(*) from nodes n where {' and '.join(where[:1])}"), params).scalar()
        if detail:
            rows = conn.execute(text(f"""
                select distinct on (n.id) n.id, n.state, n.verification, n.merged_into, n.data,
                       cd.draft_id, nd.state as draft_state, nd.data as draft_data
                from nodes n
                left join committed_drafts cd on cd.node_id = n.id
                left join node_drafts nd on nd.id = cd.draft_id
                where {cond} order by n.id limit :limit
            """), params).all()
            nodes = [{**_full_node(r, r.data or {}),
                      "trace": _format_node_trace(r.draft_state, r.draft_data, r.verification,
                                                  str(r.draft_id) if r.draft_id else None)} for r in rows]
        else:
            rows = conn.execute(text(f"""
                select n.id, n.state, n.data ->> 'name' as name, n.data ->> 'type' as type
                from nodes n where {cond} order by n.id limit :limit
            """), params).all()
            nodes = [{"id": str(r.id), "state": r.state, "name": r.name or "Unnamed", "type": r.type or "Entity",
                      "is_draft": False} for r in rows]
        next_cursor = nodes[-1]["id"] if len(rows) == limit else None

        # drafts not committed into a node, on the first page only (a committed draft shows through its node)
        if include_drafts and after is None:
            names = {n["name"] for n in nodes}
            draft_rows = conn.execute(
                text("select nd.id, nd.state, nd.data from node_drafts nd "
                     "where not exists (select 1 from committed_drafts cd where cd.draft_id = nd.id) "
                     "order by nd.id limit :limit"),
                {"limit": limit},
            ).all()
            for d in draft_rows:
                view = _draft_node(d)
                if view and view["name"] not in names:
                    names.add(view["name"])
                    nodes.append(view if detail else {k: view[k] for k in ("id", "state", "name", "type", "is_draft")})

    return {"nodes": nodes, "total": total, "next_cursor": next_cursor}


@router.get("/nodes/search")
def search_nodes(request: Request, q: str = Query(..., min_length=1), limit: int = Query(50, ge=1, le=500)) -> dict:
    """Active nodes whose name contains q (case-insensitive), via the trigram index: fast at any graph size."""
    with request.app.state.engine.connect() as conn:
        rows = conn.execute(text("""
            select id, state, data ->> 'name' as name, data ->> 'type' as type from nodes
            where state = 'Active' and lower(data ->> 'name') like '%' || lower(:q) || '%'
            order by length(data ->> 'name'), id limit :limit
        """), {"q": q.replace("%", r"\%").replace("_", r"\_"), "limit": limit}).all()
    return {"nodes": [{"id": str(r.id), "state": r.state, "name": r.name, "type": r.type or "Entity",
                       "is_draft": False} for r in rows]}


@router.get("/nodes/{node_id}")
def get_node_detail(node_id: UUID, request: Request) -> dict:
    """One node with its facts and trace (the graph view lists nodes without them)."""
    with request.app.state.engine.connect() as conn:
        r = conn.execute(text("""
            select distinct on (n.id) n.id, n.state, n.verification, n.merged_into, n.data,
                   cd.draft_id, nd.state as draft_state, nd.data as draft_data
            from nodes n
            left join committed_drafts cd on cd.node_id = n.id
            left join node_drafts nd on nd.id = cd.draft_id
            where n.id = :id
        """), {"id": node_id}).first()
        if r is None:
            d = conn.execute(text("select id, state, data from node_drafts where id = :id"), {"id": node_id}).first()
            view = d and _draft_node(d)
            if not view:
                raise NotFound("node not found")
            return view
    return {**_full_node(r, r.data or {}),
            "trace": _format_node_trace(r.draft_state, r.draft_data, r.verification,
                                        str(r.draft_id) if r.draft_id else None)}


@router.get("/nodes/{node_id}/neighbors")
def node_neighbors(node_id: UUID, request: Request, depth: int = Query(1, ge=1, le=3),
                   limit: int = Query(500, ge=1, le=NEIGHBOR_CAP)) -> dict:
    """The Active subgraph within `depth` relations of a node: lightweight nodes and the relations between them.
    Walks relations by the source/target indexes, so its cost follows the neighborhood, not the graph."""
    with request.app.state.engine.connect() as conn:
        seen, frontier = {str(node_id)}, {str(node_id)}
        for _ in range(depth):
            if not frontier or len(seen) >= limit:
                break
            rows = conn.execute(text("""
                select case when source = any(cast(:f as uuid[])) then target else source end as other
                from relations
                where state = 'Active' and (source = any(cast(:f as uuid[])) or target = any(cast(:f as uuid[])))
                limit :cap
            """), {"f": list(frontier), "cap": limit}).all()
            frontier = {str(r.other) for r in rows} - seen
            frontier = set(list(frontier)[: max(0, limit - len(seen))])
            seen |= frontier
        ids = list(seen)
        nodes = conn.execute(text("""
            select id, state, data ->> 'name' as name, data ->> 'type' as type from nodes where id = any(cast(:ids as uuid[]))
        """), {"ids": ids}).all()
        rels = conn.execute(text("""
            select id, source, type, target, state from relations
            where state = 'Active' and source = any(cast(:ids as uuid[])) and target = any(cast(:ids as uuid[]))
        """), {"ids": ids}).all()
    if not nodes:
        raise NotFound("node not found")
    names = {str(n.id): n.name for n in nodes}
    return {
        "nodes": [{"id": str(n.id), "state": n.state, "name": n.name or "Unnamed", "type": n.type or "Entity",
                   "is_draft": False} for n in nodes],
        "relations": [{"id": str(r.id), "source": str(r.source), "source_name": names.get(str(r.source), ""),
                       "type": r.type, "target": str(r.target), "target_name": names.get(str(r.target), ""),
                       "state": r.state, "is_draft": False} for r in rels],
        "truncated": len(seen) >= limit,
    }


@router.get("/nodes/{node_id}/trace")
def node_trace(node_id: UUID, request: Request) -> dict:
    with request.app.state.engine.connect() as conn:
        row = conn.execute(
            text("""
                select n.id, n.state, n.verification, n.data,
                       cd.draft_id, nd.state as draft_state, nd.data as draft_data
                from nodes n
                left join committed_drafts cd on cd.node_id = n.id
                left join node_drafts nd on nd.id = cd.draft_id
                where n.id = :id
            """),
            {"id": node_id},
        ).first()

        if not row:
            # Check if it is a draft id directly
            draft_row = conn.execute(
                text("select id, state, data from node_drafts where id = :id"),
                {"id": node_id},
            ).first()
            if not draft_row:
                raise NotFound("node not found")
            c = draft_row.data.get("attempts", [{}])[-1].get("candidate", {})
            return {
                "id": str(draft_row.id),
                "name": c.get("name"),
                "type": c.get("type"),
                "state": draft_row.state,
                "trace": _format_node_trace(draft_row.state, draft_row.data, "agent-draft", str(draft_row.id)),
            }

        data = row.data or {}
        trace = _format_node_trace(row.draft_state, row.draft_data, row.verification, str(row.draft_id) if row.draft_id else None)
        return {
            "id": str(row.id),
            "name": data.get("name"),
            "type": data.get("type"),
            "state": row.state,
            "verification": row.verification,
            "trace": trace,
        }


@router.get("/relations")
def list_relations(request: Request, include_drafts: bool = Query(True), limit: int = Query(100, ge=1, le=MAX_PAGE),
                   after: UUID | None = Query(None, description="cursor: the next_cursor of the previous page")) -> dict:
    """One page of relations, oldest first. `total` counts every relation. Draft edges come on the first page
    only, and their end names are looked up for those edges alone (it read every node and draft before)."""
    with request.app.state.engine.connect() as conn:
        total = conn.execute(text("select count(*) from relations")).scalar()
        rows = conn.execute(
            text(f"""
                select r.id, r.source, r.type, r.target, r.state,
                       s.data->>'name' as source_name,
                       t.data->>'name' as target_name
                from relations r
                left join nodes s on s.id = r.source
                left join nodes t on t.id = r.target
                {"where r.id > :after" if after else ""}
                order by r.id limit :limit
            """),
            {"limit": limit, "after": after},
        ).all()
        next_cursor = str(rows[-1].id) if len(rows) == limit else None

        relations = []
        seen_triples = set()

        for r in rows:
            triple_key = (str(r.source), str(r.type), str(r.target))
            seen_triples.add(triple_key)
            relations.append({
                "id": str(r.id),
                "source": str(r.source),
                "source_name": r.source_name or str(r.source)[:8],
                "type": r.type,
                "target": str(r.target),
                "target_name": r.target_name or str(r.target)[:8],
                "state": r.state,
                "is_draft": False,
            })

        if include_drafts and after is None:
            edge_rows = conn.execute(
                text("select id, state, data from edge_drafts order by id limit :limit"),
                {"limit": limit},
            ).all()
            ends = {str(e) for er in edge_rows for side in ("source", "target")
                    if (e := (er.data or {}).get(side, {}).get("node_id") or (er.data or {}).get(side, {}).get("draft_id"))}
            # names of these edges' ends only: a node by id, else a draft's latest candidate
            node_map = {str(r.id): r.name for r in conn.execute(
                text("select id, data->>'name' as name from nodes where id = any(cast(:ids as uuid[]))"),
                {"ids": list(ends)}) if r.name}
            for dn in conn.execute(text("select id, data from node_drafts where id = any(cast(:ids as uuid[]))"),
                                   {"ids": [e for e in ends if e not in node_map]}):
                attempts = dn.data.get("attempts", [])
                if attempts and (name := attempts[-1].get("candidate", {}).get("name")):
                    node_map[str(dn.id)] = name

            for er in edge_rows:
                data = er.data or {}
                rel_type = data.get("type")
                if not rel_type or rel_type == "none":
                    continue

                src_id = data.get("source", {}).get("node_id") or data.get("source", {}).get("draft_id")
                tgt_id = data.get("target", {}).get("node_id") or data.get("target", {}).get("draft_id")

                if src_id and tgt_id:
                    src_str = str(src_id)
                    tgt_str = str(tgt_id)
                    triple_key = (src_str, rel_type, tgt_str)
                    if triple_key not in seen_triples:
                        seen_triples.add(triple_key)
                        relations.append({
                            "id": str(er.id),
                            "source": src_str,
                            "source_name": node_map.get(src_str, src_str[:8]),
                            "type": rel_type,
                            "target": tgt_str,
                            "target_name": node_map.get(tgt_str, tgt_str[:8]),
                            "state": f"Draft ({er.state})",
                            "is_draft": True,
                        })

    return {"relations": relations, "total": total, "next_cursor": next_cursor}


@router.get("/stats")
def graph_stats(request: Request) -> dict:
    with request.app.state.engine.connect() as conn:
        node_count = conn.execute(text("select count(*) from nodes where state = 'Active'")).scalar() or 0
        retired_nodes = conn.execute(text("select count(*) from nodes where state = 'Retired'")).scalar() or 0
        relation_count = conn.execute(text("select count(*) from relations where state = 'Active'")).scalar() or 0
        draft_count = conn.execute(text("select count(*) from node_drafts")).scalar() or 0
        accepted_drafts = conn.execute(text("select count(*) from node_drafts where state = 'Accepted'")).scalar() or 0
        held_out_count = conn.execute(text("select count(*) from node_drafts where state = 'HeldOut'")).scalar() or 0
        edge_drafts_count = conn.execute(text("select count(*) from edge_drafts")).scalar() or 0

    return {
        "active_nodes": node_count,
        "retired_nodes": retired_nodes,
        "active_relations": relation_count,
        "total_drafts": draft_count,
        "accepted_drafts": accepted_drafts,
        "held_out_drafts": held_out_count,
        "edge_drafts": edge_drafts_count,
    }


def community_llm():
    """The model that writes community summaries: the check model (fast, cheap) or the local endpoint."""
    from kg.shared import settings

    if settings.LLM_PROVIDER == "anthropic":
        from kg.semantic.llm_anthropic import AnthropicLlm

        return AnthropicLlm(model=settings.CHECK_CLAUDE_MODEL, effort=None)
    from kg.semantic.llm_openai_compat import OpenAICompatLlm

    return OpenAICompatLlm()


@router.get("/communities")
def list_communities(request: Request) -> dict:
    from kg.graph.public import CommunityQueries

    items = CommunityQueries(request.app.state.engine).all()
    return {"communities": items, "count": len(items)}


@router.post("/communities/rebuild")
def rebuild_communities(request: Request) -> dict:
    """Detect communities again and summarise the new or changed ones (unchanged ones keep their summary)."""
    from kg.graph.public import build_communities

    return build_communities(request.app.state.engine, community_llm())
