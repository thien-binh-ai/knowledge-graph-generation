from sqlalchemy import Engine, text

from kg.shared import persist

COMMUNITIES_LOCK = 0x6B68  # one rebuild at a time; the graph lock (0x6B67) is not taken: this only reads the graph


def _fact_text(f) -> str:
    return f.get("text", "") if isinstance(f, dict) else str(f)


class SqlCommunityStore:
    def __init__(self, engine: Engine):
        self._engine = engine

    def snapshot(self):
        with self._engine.connect() as conn:
            nodes = conn.execute(text("select id, data from nodes where state = 'Active'")).all()
            rels = conn.execute(text("select source, type, target from relations where state = 'Active'")).all()
        return ([{"id": str(r.id), "name": r.data["name"], "type": r.data["type"],
                  "facts": [_fact_text(f) for f in r.data["facts"]]} for r in nodes],
                [(str(r.source), r.type, str(r.target)) for r in rels])

    def existing(self):
        with self._engine.connect() as conn:
            rows = conn.execute(text("select id, data from communities")).all()
        return [{"id": str(r.id), **r.data} for r in rows]

    def replace(self, communities):
        with self._engine.begin() as conn:
            conn.execute(text("select pg_advisory_xact_lock(:k)"), {"k": COMMUNITIES_LOCK})
            conn.execute(text("delete from communities"))
            for c in communities:
                conn.execute(text("insert into communities (id, data) values (:id, :data)"),
                             {"id": c["id"], "data": persist.bind({k: v for k, v in c.items() if k != "id"})})
