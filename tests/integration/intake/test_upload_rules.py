import threading

import pytest

from kg.intake.application.upload_document import upload_document
from kg.intake.domain.source_document import SourceDocument
from kg.intake.infrastructure.sql_repository import SqlIntakeUnitOfWork
from kg.shared.errors import Rejected
from kg.shared.ids import new_id


def test_empty_file_rejected():  # case 3
    with pytest.raises(Rejected, match="empty"):
        SourceDocument.upload(new_id(), "a.txt", b"")


def test_same_hash_twice_rejected_and_names_existing(db):  # case 2
    first = upload_document(SqlIntakeUnitOfWork(db), "a.txt", b"same")
    with pytest.raises(Rejected, match=str(first.id)):
        upload_document(SqlIntakeUnitOfWork(db), "b.txt", b"same")


def test_concurrent_double_submit_one_wins(db):  # C1 concurrency column
    barrier, results = threading.Barrier(2), []

    def submit():
        barrier.wait()
        try:
            results.append(upload_document(SqlIntakeUnitOfWork(db), "a.txt", b"race"))
        except Rejected as e:
            results.append(e)

    threads = [threading.Thread(target=submit) for _ in range(2)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert sorted(type(r).__name__ for r in results) == ["Rejected", "SourceDocument"]
