"""The only reads other modules may make into Intake (§4 context map)."""

from sqlalchemy import Engine, text

from kg.shared import persist


class IntakeQueries:
    def __init__(self, engine: Engine):
        self._engine = engine

    def document(self, document_id: str) -> dict | None:
        with self._engine.connect() as conn:
            row = conn.execute(
                text(
                    "select d.state, max(v.number) as version from documents d "
                    "join document_versions v on v.document_id = d.id where d.id = :id group by d.state"
                ),
                {"id": document_id},
            ).first()
        return row and {"state": row.state, "version": row.version}

    def passages(self, document_id: str, version: int, ids: list[str] | None = None) -> list[dict]:
        """Passages of one version in reading order, optionally only `ids`."""
        with self._engine.connect() as conn:
            rows = conn.execute(
                text(
                    "select id, position, text from passages where document_id = :d and version_number = :v "
                    "and (cast(:ids as uuid[]) is null or id = any(cast(:ids as uuid[]))) order by position"
                ),
                {"d": document_id, "v": version, "ids": ids},
            )
            return [{"id": str(r.id), "position": r.position, "text": r.text} for r in rows]

    def search_passages(self, document_id: str, version: int, vector: list[float], k: int) -> list[dict]:
        """Nearest passages inside one version only (A3); exact scan, see D9."""
        with self._engine.connect() as conn:
            rows = conn.execute(
                text(
                    "select id, position, text, 1 - (embedding <=> cast(:q as vector)) as cosine from passages "
                    "where document_id = :d and version_number = :v order by embedding <=> cast(:q as vector) limit :k"
                ),
                {"d": document_id, "v": version, "q": persist.vector(vector), "k": k},
            )
            return [{"id": str(r.id), "position": r.position, "text": r.text, "cosine": r.cosine} for r in rows]
