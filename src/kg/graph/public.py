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
            "facts_embedding": n.facts_embedding, "verification": n.verification, **extra}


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

    def active_by_name(self, name: str, type: str) -> str | None:
        """The id of an Active root with this name and type, or None. Case is ignored, and so are extra spaces
        in the name and type asked for. The name is matched as stored, through the nodes_name_lower index: this
        runs once per draft, and normalising every stored name scanned the whole table (about 1 ms of query time
        now, 25-90 ms before, at 2,000 nodes). A stored name with odd spacing is missed, and its draft is then
        checked like any other."""
        n, t = " ".join((name or "").lower().split()), " ".join((type or "").lower().split())
        if not n or not t:
            return None
        with self._engine.connect() as conn:
            row = conn.execute(text(
                "select id from nodes where state = 'Active' and lower(data ->> 'name') = :n "
                "and regexp_replace(lower(btrim(data ->> 'type')), '\\s+', ' ', 'g') = :t order by id limit 1"
            ), {"n": n, "t": t}).first()
        return str(row.id) if row else None

    def active_roots(self) -> list[dict]:
        """Every Active root. Loads the whole graph: for small graphs and tests only, never on a request path."""
        with self._engine.connect() as conn:
            rows = conn.execute(text(f"select {NODE_COLUMNS} from nodes where state = 'Active'")).all()
        return [_view(load_node(r)) for r in rows]

    def missing_facts_vectors(self, k: int) -> list[dict]:
        """Up to k Active roots committed before facts vectors were stored (their facts_embedding is null)."""
        with self._engine.connect() as conn:
            rows = conn.execute(text(
                "select id, data from nodes where state = 'Active' and facts_embedding is null order by id limit :k"
            ), {"k": k}).all()
        return [{"id": str(r.id), "text": " ".join(_fact_text(f) for f in r.data.get("facts", [])) or r.data["name"]}
                for r in rows]

    def store_facts_vectors(self, vectors: dict[str, list[float]]) -> None:
        """Backfill only: a column write with no version bump, so no commit's optimistic lock is disturbed."""
        with self._engine.begin() as conn:
            for node_id, v in vectors.items():
                conn.execute(text("update nodes set facts_embedding = cast(:v as vector) "
                                  "where id = :id and facts_embedding is null"), {"id": node_id, "v": persist.vector(v)})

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


class CommunityQueries:
    """Read-only: the summarised communities, for global questions."""

    def __init__(self, engine: Engine):
        self._engine = engine

    def all(self) -> list[dict]:
        """Every community, largest first: {id, title, summary, findings, size, node_ids, built_at}."""
        with self._engine.connect() as conn:
            rows = conn.execute(text(
                "select id, data, built_at from communities "
                "order by jsonb_array_length(data -> 'node_ids') desc, id")).all()
        return [{"id": str(r.id), "title": r.data["title"], "summary": r.data["summary"],
                 "findings": r.data["findings"], "size": len(r.data["node_ids"]), "node_ids": r.data["node_ids"],
                 "built_at": r.built_at.isoformat()} for r in rows]


def build_communities(engine: Engine, llm) -> dict:
    """Rebuild the communities and summarise new or changed ones with `llm` (an LlmGateway)."""
    from kg.graph.application.build_communities import build_communities as run
    from kg.graph.infrastructure.community_summariser_llm import LlmCommunitySummariser
    from kg.graph.infrastructure.sql_communities import SqlCommunityStore

    return run(SqlCommunityStore(engine), LlmCommunitySummariser(llm))
