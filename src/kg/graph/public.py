"""The only reads other modules may make into the Knowledge Graph (§4). Read-only: no graph lock."""

from sqlalchemy import Engine, text

from kg.graph.domain.union_find import find
from kg.graph.infrastructure.sql_repositories import NODE_COLUMNS, load_node
from kg.shared import persist


def _fact_text(f) -> str:
    if isinstance(f, dict):
        return f.get("text", "")
    return str(f)


def _view(n, **extra) -> dict:
    return {"id": n.id, "name": n.name, "type": n.type, "aliases": n.aliases, "keywords": n.keywords,
            "invariants": n.invariants, "facts": [_fact_text(f) for f in n.facts], "embedding": n.embedding,
            "verification": n.verification, **extra}


class GraphQueries:
    def __init__(self, engine: Engine):
        self._engine = engine

    def nearest_active_roots(self, vector: list[float], k: int) -> list[dict]:
        """Active roots only (Merged and Retired never), nearest first, via the HNSW index (D9)."""
        with self._engine.connect() as conn:
            rows = conn.execute(text(
                f"select {NODE_COLUMNS}, 1 - (embedding <=> cast(:q as vector)) as cosine from nodes "
                "where state = 'Active' order by embedding <=> cast(:q as vector) limit :k"
            ), {"q": persist.vector(vector), "k": k}).all()
        return [_view(load_node(r), cosine=r.cosine) for r in rows]

    def active_roots(self) -> list[dict]:
        """Every Active root (mapping warms its caches with them)."""
        with self._engine.connect() as conn:
            rows = conn.execute(text(f"select {NODE_COLUMNS} from nodes where state = 'Active'")).all()
        return [_view(load_node(r)) for r in rows]

    def keyword_match(self, keywords: list[str], k: int) -> list[dict]:
        words = [w.lower() for w in keywords]
        if not words:
            return []
        with self._engine.connect() as conn:
            rows = conn.execute(text(
                f"select {NODE_COLUMNS} from nodes where state = 'Active' and "
                "(jsonb_exists_any(data -> 'keywords', cast(:w as text[])) or lower(data ->> 'name') = any(cast(:w as text[]))) "
                "limit :k"
            ), {"w": words, "k": k}).all()
        return [_view(load_node(r)) for r in rows]

    def get_root(self, node_id: str) -> dict | None:
        with self._engine.connect() as conn:
            def parent(i):
                p = conn.execute(text("select merged_into from nodes where id = :id"), {"id": i}).scalar()
                return p and str(p)

            root, _ = find(node_id, parent)
            rows = conn.execute(text(f"select {NODE_COLUMNS} from nodes where id = :id"), {"id": root}).all()
        return _view(load_node(rows[0])) if rows else None

    def nodes_of_type(self, type: str, k: int) -> list[dict]:
        """Active roots whose type matches (case-insensitive), by name."""
        with self._engine.connect() as conn:
            rows = conn.execute(text(
                f"select {NODE_COLUMNS} from nodes where state = 'Active' and lower(data ->> 'type') = lower(:t) "
                "order by data ->> 'name' limit :k"
            ), {"t": type.strip(), "k": k}).all()
        return [_view(load_node(r)) for r in rows]

    def node_types(self) -> list[dict]:
        """Types of Active roots with their node counts, most common first."""
        with self._engine.connect() as conn:
            rows = conn.execute(text(
                "select data ->> 'type' as type, count(*) as n from nodes where state = 'Active' "
                "group by 1 order by 2 desc, 1"
            )).all()
        return [{"type": r.type, "nodes": r.n} for r in rows]

    def was_merged(self, node_id: str) -> bool:
        """The merge judge joined something into this root: another node, or a second draft."""
        with self._engine.connect() as conn:
            return bool(conn.execute(text(
                "select exists(select 1 from nodes where merged_into = cast(:n as uuid)) "
                "or (select count(*) from committed_drafts where node_id = cast(:n as uuid)) > 1"), {"n": node_id}).scalar())

    def relations_of(self, node_id: str) -> list[dict]:
        """Active relations into and out of a root, each with the name of the node at the other end."""
        with self._engine.connect() as conn:
            rows = conn.execute(text(
                "select r.type, r.source, r.target, s.data ->> 'name' as source_name, t.data ->> 'name' as target_name "
                "from relations r join nodes s on s.id = r.source join nodes t on t.id = r.target "
                "where r.state = 'Active' and (r.source = cast(:n as uuid) or r.target = cast(:n as uuid))"
            ), {"n": node_id}).all()
        return [{"direction": "out", "type": r.type, "node_id": str(r.target), "name": r.target_name}
                if str(r.source) == node_id else
                {"direction": "in", "type": r.type, "node_id": str(r.source), "name": r.source_name} for r in rows]

    def sample_agent_verified(self, n: int) -> list[dict]:
        """Up to n Active agent-verified roots with fact provenance, for the regression check (A5, A16)."""
        with self._engine.connect() as conn:
            rows = conn.execute(text(
                f"select {NODE_COLUMNS} from nodes where state = 'Active' and verification = 'agent' "
                "order by random() limit :n"
            ), {"n": n}).all()
        nodes = [load_node(r) for r in rows]
        return [{"id": x.id, "name": x.name, "provenance": [p for f in x.facts for p in f["provenance"]]} for x in nodes]
