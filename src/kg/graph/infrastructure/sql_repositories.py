import re

from sqlalchemy import Connection, text

from kg.graph.domain.knowledge_node import KnowledgeNode
from kg.graph.domain.relation import Relation
from kg.graph.domain.union_find import find
from kg.shared import persist
from kg.shared.uow import UnitOfWork

GRAPH_LOCK = 0x6B67  # pg_advisory_xact_lock key for the serialised graph writer (D5)

_HAS_PASSAGE = (
    "exists (select 1 from jsonb_array_elements({arr}) f{inner} where {p} ->> 'passage_id' = any(:ids))"
)


def core_name(name: str) -> str:
    """The name without its (qualifiers), case and spacing: "Level A (term score)" → "level a"."""
    return " ".join(re.sub(r"\([^)]*\)", " ", name or "").lower().split())


def same_name(a: str, b: str) -> bool:
    """Two core names name the same thing: equal, or one is the other with words added around it ("level a"
    and "plan level a"), matched as whole words so "level a" is not in "level ab". A one-word name only matches
    an equal one: a single word such as a level name occurs inside many other names."""
    x, y = a.split(), b.split()
    if not x or not y:
        return False
    if x == y:
        return True
    short, long = (x, y) if len(x) < len(y) else (y, x)
    return len(short) >= 2 and any(long[i:i + len(short)] == short for i in range(len(long) - len(short) + 1))


def load_node(r) -> KnowledgeNode:
    d = r.data
    return KnowledgeNode(str(r.id), r.state, d["name"], d["type"], d["facts"], d["keywords"], d["invariants"],
                         d["aliases"], r.verification, persist.parse_vector(r.embedding),
                         r.merged_into and str(r.merged_into), r.version,
                         facts_embedding=persist.parse_vector(getattr(r, "facts_embedding", None)))


NODE_COLUMNS = ("id, state, merged_into, verification, embedding::text as embedding, "
                "facts_embedding::text as facts_embedding, data, version")


class SqlNodeRepository:
    def __init__(self, conn: Connection, embedding_model: str):
        self._conn, self._model = conn, embedding_model

    def _nodes(self, where: str, **params) -> list[KnowledgeNode]:
        return [load_node(r) for r in self._conn.execute(text(f"select {NODE_COLUMNS} from nodes where {where}"), params)]

    def get(self, id):
        rows = self._nodes("id = :id", id=id)
        return rows[0] if rows else None

    def save(self, n):
        persist.save(self._conn, "nodes", n, {
            "state": n.state, "merged_into": n.merged_into, "verification": n.verification,
            "embedding": persist.vector(n.embedding), "embedding_model": self._model,
            "facts_embedding": persist.vector(n.facts_embedding),
            "data": {"name": n.name, "type": n.type, "aliases": n.aliases, "facts": n.facts,
                     "keywords": n.keywords, "invariants": n.invariants},
        })

    def _parent(self, id: str) -> str | None:
        p = self._conn.execute(text("select merged_into from nodes where id = :id"), {"id": id}).scalar()
        return p and str(p)

    def find(self, id):
        root, path = find(id, self._parent)
        if len(path) > 1:  # path compression; a pointer change only, so no aggregate version bump
            self._conn.execute(text("update nodes set merged_into = :r where id = any(cast(:ids as uuid[]))"),
                               {"r": root, "ids": path})
        return root

    def members(self, root_id):
        return [str(i) for i in self._conn.execute(text(
            "with recursive m(id) as (select cast(:id as uuid) union "
            "select n.id from nodes n join m on n.merged_into = m.id) select id from m"
        ), {"id": root_id}).scalars()]

    def similar(self, vector, min_cosine, name=""):
        rows = self._conn.execute(text(
            f"select {NODE_COLUMNS}, 1 - (embedding <=> cast(:q as vector)) as cosine from nodes "
            "where state <> 'Merged' order by embedding <=> cast(:q as vector) limit 10"
        ), {"q": persist.vector(vector)}).all()
        # The 10 nearest are often the other levels of one scale (they embed alike), which hides the node of the
        # same name from another document; a name match is worth a Judge call at any cosine above the threshold.
        # The match is by words (same_name), so a name written with more words ("plan level a") is found too.
        core = core_name(name)
        if core:
            seen = {r.id for r in rows}
            rows += [r for r in self._conn.execute(text(
                f"select {NODE_COLUMNS}, 1 - (embedding <=> cast(:q as vector)) as cosine from nodes "
                "where state <> 'Merged' and (lower(data ->> 'name') like '%' || :c || '%' "
                "or :c like '%' || btrim(lower(split_part(data ->> 'name', '(', 1))) || '%') "
                "order by embedding <=> cast(:q as vector) limit 20"
            ), {"q": persist.vector(vector), "c": core}).all()
                     if r.id not in seen and same_name(core_name(r.data["name"]), core)]
        return [(load_node(r), r.cosine) for r in rows if r.cosine >= min_cosine]

    def with_passages(self, passage_ids):
        return self._nodes(
            "state = 'Active' and " + _HAS_PASSAGE.format(
                arr="data -> 'facts'", inner=", jsonb_array_elements(f -> 'provenance') p", p="p"),
            ids=passage_ids)

    def committed(self, draft_id):
        return bool(self._conn.execute(text("select 1 from committed_drafts where draft_id = :d"), {"d": draft_id}).first())

    def mark_committed(self, draft_id, node_id):
        self._conn.execute(text("insert into committed_drafts values (:d, :n)"), {"d": draft_id, "n": node_id})


class SqlRelationRepository:
    def __init__(self, conn: Connection):
        self._conn = conn

    def _rels(self, where: str, **params) -> list[Relation]:
        return [Relation(str(r.id), str(r.source), r.type, str(r.target), r.state, r.data["provenance"], r.version)
                for r in self._conn.execute(text(f"select * from relations where {where}"), params)]

    def get(self, id):
        rows = self._rels("id = :id", id=id)
        return rows[0] if rows else None

    def save(self, r):
        persist.save(self._conn, "relations", r, {
            "source": r.source, "type": r.type, "target": r.target, "state": r.state,
            "data": {"provenance": r.provenance},
        })

    def by_triple(self, source, type, target):
        rows = self._rels("source = :s and type = :t and target = :g order by state = 'Active' desc, id desc limit 1",
                          s=source, t=type.strip().lower(), g=target)
        return rows[0] if rows else None

    def touching(self, node_ids):
        return self._rels("state = 'Active' and (source = any(cast(:ids as uuid[])) or target = any(cast(:ids as uuid[])))",
                          ids=node_ids)

    def with_passages(self, passage_ids):
        return self._rels("state = 'Active' and " + _HAS_PASSAGE.format(arr="data -> 'provenance'", inner="", p="f"),
                          ids=passage_ids)

    def committed(self, edge_draft_id):
        return bool(self._conn.execute(text("select 1 from committed_edges where edge_draft_id = :e"),
                                       {"e": edge_draft_id}).first())

    def mark_committed(self, edge_draft_id, relation_id):
        self._conn.execute(text("insert into committed_edges values (:e, :r)"), {"e": edge_draft_id, "r": relation_id})


class SqlGraphUnitOfWork(UnitOfWork):
    def __init__(self, engine, embedding_model: str = "", lock: bool = True):
        super().__init__(engine)
        self._model, self._lock = embedding_model, lock

    def reading(self) -> "SqlGraphUnitOfWork":
        return SqlGraphUnitOfWork(self._engine, self._model, lock=False)

    def _bind(self, conn: Connection) -> None:
        if self._lock:
            conn.execute(text("select pg_advisory_xact_lock(:k)"), {"k": GRAPH_LOCK})  # D5
        self.nodes = SqlNodeRepository(conn, self._model)
        self.relations = SqlRelationRepository(conn)
