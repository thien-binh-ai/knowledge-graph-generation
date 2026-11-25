import pytest
from sqlalchemy import text

from kg.intake.application.upload_document import upload_document
from kg.intake.domain.source_document import SourceDocument
from kg.intake.infrastructure.sql_repository import SqlIntakeUnitOfWork
from kg.shared.ids import new_id


def test_round_trip_and_outbox_row_in_same_transaction(db):
    doc = upload_document(SqlIntakeUnitOfWork(db), "a.txt", b"hello")

    with SqlIntakeUnitOfWork(db) as uow:
        loaded = uow.documents.get(doc.id)
    assert loaded.state == "Uploaded"
    assert loaded.versions == doc.versions

    with db.connect() as conn:
        rows = conn.execute(text("select name, payload from outbox")).all()
    assert [(r.name, r.payload["document_id"]) for r in rows] == [("DocumentUploaded", doc.id)]


def test_failed_transaction_leaves_neither_document_nor_outbox_row(db):
    uow = SqlIntakeUnitOfWork(db)
    with pytest.raises(RuntimeError):
        with uow:
            uow.documents.save(SourceDocument.upload(new_id(), "a.txt", b"x"))
            raise RuntimeError("storage down")

    with db.connect() as conn:
        assert conn.execute(text("select count(*) from documents")).scalar() == 0
        assert conn.execute(text("select count(*) from outbox")).scalar() == 0
