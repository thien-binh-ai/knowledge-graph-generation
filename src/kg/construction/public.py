"""Reads other modules (and the API) may make into Construction."""

from sqlalchemy import Engine, text


class ConstructionQueries:
    def __init__(self, engine: Engine):
        self._engine = engine

    def held_out(self, after: str | None = None, limit: int = 50) -> list[dict]:
        """The review queue, keyset-paginated by draft id (D9)."""
        with self._engine.connect() as conn:
            rows = conn.execute(
                text(
                    "select id, batch_id, data from node_drafts where state = 'HeldOut' "
                    "and (cast(:after as uuid) is null or id > cast(:after as uuid)) order by id limit :n"
                ),
                {"after": after, "n": limit},
            )
            return [{"draft_id": str(r.id), "batch_id": str(r.batch_id), "document_id": r.data["document_id"],
                     "candidate": r.data["attempts"][-1]["candidate"],
                     "critiques": [a["critique"] for a in r.data["attempts"]]} for r in rows]
