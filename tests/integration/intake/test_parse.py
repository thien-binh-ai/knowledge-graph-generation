from sqlalchemy import text

from kg.intake.application.parse_document import parse_document
from kg.intake.application.upload_document import upload_document
from kg.intake.infrastructure.parser import parse
from kg.intake.infrastructure.sql_repository import SqlIntakeUnitOfWork
from kg.intake.public import IntakeQueries
from kg.semantic.fakes import FakeEmbedder
from kg.shared import outbox


def test_parse_stores_passages_with_embeddings_and_search_stays_in_version(db):  # case 4 (Parsed part)
    a = upload_document(SqlIntakeUnitOfWork(db), "a.txt", b"The login timeout is 5 s. Sessions expire daily.")
    b = upload_document(SqlIntakeUnitOfWork(db), "b.txt", b"The login timeout is 5 s in system B.")
    emb = FakeEmbedder()
    for d in (a, b):
        parse_document(SqlIntakeUnitOfWork(db), parse, emb, d.id)

    with SqlIntakeUnitOfWork(db) as uow:
        assert uow.documents.get(a.id).state == "Parsed"
    hits = IntakeQueries(db).search_passages(a.id, 1, emb.embed(["login timeout"])[0], 5)
    assert [h["text"] for h in hits][0] == "The login timeout is 5 s."
    assert len(hits) == 2  # only document a's passages
    with db.connect() as conn:
        assert conn.execute(text("select count(*) from passages where embedding is not null")).scalar() == 3


def test_unreadable_file_is_parse_failed_and_retryable(db):  # case 5
    d = upload_document(SqlIntakeUnitOfWork(db), "a.bin", b"\xff\xfe\x00bad")
    parse_document(SqlIntakeUnitOfWork(db), parse, FakeEmbedder(), d.id)
    with SqlIntakeUnitOfWork(db) as uow:
        assert uow.documents.get(d.id).state == "Uploaded"
    with db.connect() as conn:
        assert "ParseFailed" in conn.execute(text("select array_agg(name) from outbox")).scalar()


def test_worker_parses_uploaded_document(db):
    d = upload_document(SqlIntakeUnitOfWork(db), "a.txt", b"One sentence. Another one.")
    emb = FakeEmbedder()
    outbox.drain(db, {"DocumentUploaded": [lambda e: parse_document(SqlIntakeUnitOfWork(db), parse, emb, e["document_id"])]})
    with SqlIntakeUnitOfWork(db) as uow:
        assert uow.documents.get(d.id).state == "Parsed"


def test_failing_handler_is_redelivered_with_backoff(db):
    upload_document(SqlIntakeUnitOfWork(db), "a.txt", b"x")
    calls = []

    def flaky(event):
        calls.append(event)
        if len(calls) == 1:
            raise ConnectionError("model down")

    handlers = {"DocumentUploaded": [flaky]}
    outbox.drain(db, handlers)
    with db.connect() as conn:
        row = conn.execute(text("select attempts, delivered_at, next_attempt_at > now() as later from outbox")).one()
    assert (row.attempts, row.delivered_at, row.later) == (1, None, True)

    with db.begin() as conn:
        conn.execute(text("update outbox set next_attempt_at = now()"))
    outbox.drain(db, handlers)
    assert len(calls) == 2
    with db.connect() as conn:
        assert conn.execute(text("select delivered_at is not null from outbox")).scalar()


def test_commit_events_are_delivered_before_older_slow_events(db):
    from kg.shared.events import DomainEvent

    with db.begin() as conn:
        outbox.write(conn, [DomainEvent("NodeDraftGenerated", {"n": 1}), DomainEvent("NodeDraftHumanApproved", {"n": 2})])
    seen = []
    handlers = {name: [lambda e, name=name: seen.append(name)] for name in ("NodeDraftGenerated", "NodeDraftHumanApproved")}
    outbox.dispatch_once(db, handlers, limit=1)
    assert seen == ["NodeDraftHumanApproved"]
