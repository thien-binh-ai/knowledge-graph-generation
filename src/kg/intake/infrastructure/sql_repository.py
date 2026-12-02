import hashlib

from sqlalchemy import Connection, text

from kg.intake.domain.source_document import DocumentVersion, Passage, SourceDocument
from kg.intake.infrastructure import object_store
from kg.shared import persist
from kg.shared.errors import Rejected, UniqueViolation
from kg.shared.uow import UnitOfWork


class SqlSourceDocumentRepository:
    def __init__(self, conn: Connection):
        self._conn = conn

    def live_with_hash(self, content_hash: str) -> str | None:
        id = self._conn.execute(
            text("select id from documents where content_hash = :h and state <> 'Deleted'"), {"h": content_hash}
        ).scalar()
        return str(id) if id else None

    def save(self, doc: SourceDocument) -> None:
        try:
            persist.save(self._conn, "documents", doc, {
                "state": doc.state,
                "content_hash": doc.current.content_hash,
                "built_version": doc.built_version,
                "pending_filename": doc.pending and doc.pending.filename,
                "pending_content": doc.pending and doc.pending.content,
            })
        except UniqueViolation as e:
            if e.constraint != "documents_content_hash":
                raise
            raise Rejected(f"duplicate of document {self.live_with_hash(doc.current.content_hash)}") from None
        for v in doc.versions:
            inserted = self._conn.execute(
                text(
                    "insert into document_versions (document_id, number, filename, content, content_hash, parsed) "
                    "values (:d, :n, :f, :c, :h, :p) on conflict (document_id, number) do update set parsed = excluded.parsed "
                    "returning xmax = 0"  # true only for a fresh insert, not the update
                ),
                {"d": doc.id, "n": v.number, "f": v.filename, "c": v.content, "h": v.content_hash, "p": v.passages is not None},
            ).scalar()
            if inserted:  # a failed put raises and rolls the upload back
                object_store.put(f"{doc.id}/v{v.number}-{v.filename}", v.filename, v.content)
            if v.passages and v.passages[0].embedding is not None:  # freshly parsed: store passages once
                self._conn.execute(
                    text(
                        "insert into passages (id, document_id, version_number, position, text, embedding, embedding_model) "
                        "values (:id, :d, :n, :pos, :t, cast(:e as vector), :m) on conflict do nothing"
                    ),
                    [{"id": p.id, "d": doc.id, "n": v.number, "pos": p.position, "t": p.text,
                      "e": persist.vector(p.embedding), "m": doc.embedding_model} for p in v.passages],
                )

    def get(self, id: str) -> SourceDocument | None:
        row = self._conn.execute(text("select * from documents where id = :id"), {"id": id}).first()
        if row is None:
            return None
        passages: dict[int, list[Passage]] = {}
        # shortcut: loads passage text of every version; fine for documents of a few thousand sentences.
        for p in self._conn.execute(
            text("select version_number, id, position, text from passages where document_id = :id order by position"),
            {"id": id},
        ):
            passages.setdefault(p.version_number, []).append(Passage(str(p.id), p.position, p.text))
        versions = [
            DocumentVersion(v.number, v.filename, bytes(v.content), v.content_hash,
                            tuple(passages.get(v.number, ())) if v.parsed else None)
            for v in self._conn.execute(
                text("select * from document_versions where document_id = :id order by number"), {"id": id}
            )
        ]
        pending = None
        if row.pending_content is not None:
            content = bytes(row.pending_content)
            pending = DocumentVersion(0, row.pending_filename, content, hashlib.sha256(content).hexdigest())
        return SourceDocument(id=str(row.id), state=row.state, versions=versions, built_version=row.built_version,
                              pending=pending, version=row.version)


class SqlIntakeUnitOfWork(UnitOfWork):
    def _bind(self, conn: Connection) -> None:
        self.documents = SqlSourceDocumentRepository(conn)
