from uuid import UUID
from fastapi import APIRouter, Query, Request
from sqlalchemy import text

from kg.shared.errors import NotFound

router = APIRouter(prefix="/graph")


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


@router.get("/nodes")
def list_nodes(
    request: Request,
    state: str = Query("Active", pattern="^(Active|Merged|Retired|all)$"),
    include_drafts: bool = Query(True),
    limit: int = Query(100, ge=1, le=500),
) -> dict:
    with request.app.state.engine.connect() as conn:
        state_filter = "" if state == "all" else "where n.state = :state"
        params = {"limit": limit}
        if state != "all":
            params["state"] = state

        rows = conn.execute(
            text(f"""
                select distinct on (n.id)
                       n.id, n.state, n.verification, n.merged_into, n.data,
                       cd.draft_id, nd.state as draft_state, nd.data as draft_data
                from nodes n
                left join committed_drafts cd on cd.node_id = n.id
                left join node_drafts nd on nd.id = cd.draft_id
                {state_filter}
                order by n.id desc limit :limit
            """),
            params,
        ).all()

        nodes = []
        committed_names = set()
        for r in rows:
            data = r.data or {}
            trace = _format_node_trace(r.draft_state, r.draft_data, r.verification, str(r.draft_id) if r.draft_id else None)
            name = data.get("name", "Unnamed")
            committed_names.add(name)
            nodes.append({
                "id": str(r.id),
                "state": r.state,
                "verification": r.verification,
                "merged_into": str(r.merged_into) if r.merged_into else None,
                "name": name,
                "type": data.get("type", "Entity"),
                "aliases": data.get("aliases", []),
                "keywords": data.get("keywords", []),
                "invariants": data.get("invariants", []),
                "facts": [f.get("text", f) if isinstance(f, dict) else f for f in data.get("facts", [])],
                "is_draft": False,
                "trace": trace,
            })

        # Include node drafts that are not yet committed into nodes table
        if include_drafts:
            # a draft committed into a node (created or merged by the judge) is shown through that node; listing it
            # again showed a merged draft under its own name as a second, thinner copy of the node
            draft_rows = conn.execute(
                text("select nd.id, nd.state, nd.data from node_drafts nd "
                     "where not exists (select 1 from committed_drafts cd where cd.draft_id = nd.id) "
                     "order by nd.id limit :limit"),
                {"limit": limit},
            ).all()

            seen_draft_names = set(committed_names)
            for d in draft_rows:
                attempts = d.data.get("attempts", [])
                candidate = attempts[-1].get("candidate", {}) if attempts else {}
                c_name = candidate.get("name")
                if c_name and c_name not in seen_draft_names:
                    seen_draft_names.add(c_name)
                    trace = _format_node_trace(d.state, d.data, "agent-draft", str(d.id))
                    nodes.append({
                        "id": str(d.id),
                        "state": f"Draft ({d.state})",
                        "verification": "agent-draft",
                        "merged_into": None,
                        "name": c_name,
                        "type": candidate.get("type", "Entity"),
                        "aliases": candidate.get("aliases", []),
                        "keywords": candidate.get("keywords", []),
                        "invariants": candidate.get("invariants", []),
                        "facts": [f.get("text", f) if isinstance(f, dict) else f for f in candidate.get("facts", [])],
                        "is_draft": True,
                        "trace": trace,
                    })

    return {"nodes": nodes, "total": len(nodes)}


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
def list_relations(request: Request, include_drafts: bool = Query(True), limit: int = Query(100, ge=1, le=500)) -> dict:
    with request.app.state.engine.connect() as conn:
        rows = conn.execute(
            text("""
                select r.id, r.source, r.type, r.target, r.state,
                       s.data->>'name' as source_name,
                       t.data->>'name' as target_name
                from relations r
                left join nodes s on s.id = r.source
                left join nodes t on t.id = r.target
                order by r.id desc limit :limit
            """),
            {"limit": limit},
        ).all()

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

        if include_drafts:
            # Map of node ID to name for fast lookup
            node_map = {}
            node_rows = conn.execute(text("select id, data->>'name' as name from nodes")).all()
            for nr in node_rows:
                node_map[str(nr.id)] = nr.name or str(nr.id)[:8]

            # Also draft nodes if any
            draft_node_rows = conn.execute(text("select id, data from node_drafts")).all()
            for dn in draft_node_rows:
                attempts = dn.data.get("attempts", [])
                if attempts:
                    c = attempts[-1].get("candidate", {})
                    node_map[str(dn.id)] = c.get("name", str(dn.id)[:8])

            edge_rows = conn.execute(
                text("select id, state, data from edge_drafts order by id limit :limit"),
                {"limit": limit},
            ).all()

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

    return {"relations": relations, "total": len(relations)}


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
