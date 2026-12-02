import pytest
from sqlalchemy import text

from kg.intake.application.upload_document import upload_document
from kg.intake.infrastructure import object_store
from kg.intake.infrastructure.sql_repository import SqlIntakeUnitOfWork


def test_each_new_version_is_put_once_and_a_failed_put_rolls_back(db, monkeypatch):
    puts = []
    monkeypatch.setattr(object_store, "put", lambda key, name, content: puts.append((key, content)))
    doc = upload_document(SqlIntakeUnitOfWork(db), "a.pdf", b"%PDF one")
    with SqlIntakeUnitOfWork(db) as uow:  # a later save of the same version must not put it again
        uow.documents.save(uow.documents.get(doc.id))
    assert puts == [(f"{doc.id}/v1-a.pdf", b"%PDF one")]

    def down(*_):
        raise ConnectionError("silo down")
    monkeypatch.setattr(object_store, "put", down)
    with pytest.raises(ConnectionError):
        upload_document(SqlIntakeUnitOfWork(db), "b.pdf", b"%PDF two")
    with db.connect() as conn:
        assert conn.execute(text("select count(*) from documents")).scalar() == 1
