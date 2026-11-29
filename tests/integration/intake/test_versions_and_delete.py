"""T13 (new version, provenance removal, revive) and T14 (delete, cancel) through the worker handlers."""

import pytest
from sqlalchemy import text

from kg.intake.application.delete_document import delete_document
from kg.intake.application.upload_new_version import upload_new_version
from kg.intake.infrastructure.sql_repository import SqlIntakeUnitOfWork
from kg.shared.errors import Rejected
from tests.fakes import FakeJudge, Pipeline

A, B, C, D, E = (f"Sentence {w} is about topic {w}." for w in ("alpha", "bravo", "charlie", "delta", "echo"))


def doc(*sentences: str) -> bytes:
    return " ".join(sentences).encode()


def new_version(db, doc_id, content):
    return upload_new_version(SqlIntakeUnitOfWork(db), doc_id, "a.txt", content)


def node_state(p, sentence):
    return p.one("select state from nodes where data -> 'facts' @> cast(:f as jsonb) "
                 "or data ->> 'name' = :n", f=f'[{{"text": "{sentence}"}}]', n=" ".join(sentence.lower().split()[:2]))


def test_new_version_rebuilds_only_changed_passages_and_removes_provenance(db):  # case 6
    p = Pipeline(db, judge=FakeJudge(False))
    doc_id = p.upload(doc(A, B, C))
    p.run()
    assert p.one("select count(*) from nodes where state = 'Active'") == 3

    assert new_version(db, doc_id, doc(A, B, D, E)) == "Uploaded"
    p.run()
    batch = p.q("select data -> 'passage_ids' as ids from batches order by id desc limit 1")[0]
    changed = {r.text for r in p.q("select text from passages where id = any(cast(:i as uuid[]))", i=batch.ids)}
    assert changed == {D, E}
    states = {r.f: r.state for r in p.q("select data -> 'facts' -> 0 ->> 'text' as f, state from nodes")}
    assert states.get(C) is None and p.one("select count(*) from nodes where state = 'Retired'") == 1
    assert p.one("select count(*) from nodes where state = 'Active'") == 4  # A, B kept; D, E new
    assert p.one("select state || built_version from documents") == "Built2"


def test_upload_while_building_is_queued_then_processed(db):  # case 7, A14
    p = Pipeline(db, judge=FakeJudge(False))
    p.scorer.down = True
    doc_id = p.upload(doc(A))
    p.run()
    assert new_version(db, doc_id, doc(A, B)) == "Building"  # queued
    assert p.one("select count(*) from document_versions") == 1

    p.scorer.down = False
    with db.begin() as conn:
        conn.execute(text("update outbox set next_attempt_at = now()"))
    p.run()
    assert p.one("select state || built_version from documents") == "Built2"
    assert p.one("select pending_content is null from documents")


def test_same_content_as_current_rejected(db):  # case 8
    p = Pipeline(db)
    doc_id = p.upload(doc(A))
    p.run()
    with pytest.raises(Rejected, match="same content"):
        new_version(db, doc_id, doc(A))


def test_new_version_duplicating_another_document_rejected(db):  # A13
    p = Pipeline(db)
    first = p.upload(doc(A))
    second = p.upload(doc(B))
    p.run()
    with pytest.raises(Rejected, match=f"duplicate of document {first}"):
        new_version(db, second, doc(A))


def test_retired_node_is_revived_by_a_matching_draft(db):  # case 29
    p = Pipeline(db, judge=FakeJudge(lambda cand, n: cand["facts"] == [f["text"] for f in n.facts]
                                     or (n.state == "Retired" and cand["name"] == n.name)))
    doc_id = p.upload(doc(A, B))
    p.run()
    new_version(db, doc_id, doc(A))
    p.run()
    assert p.one("select count(*) from nodes where state = 'Retired'") == 1
    new_version(db, doc_id, doc(A, B))  # the earlier content again (C3 reversal)
    p.run()
    assert p.one("select count(*) from nodes where state = 'Retired'") == 0
    assert "NodeRevived" in p.events()
    assert p.one("select count(*) from nodes") == 2


def test_delete_retires_sole_provenance_node_and_its_relations(db):  # case 9
    p = Pipeline(db, judge=FakeJudge(False))
    first, second = "Alpha precedes Bravo in order.", "Bravo comes last in the list."
    p.generator.nodes = [
        {"key": "a", "name": "Alpha", "type": "t", "facts": [first], "keywords": [], "invariants": []},
        {"key": "b", "name": "Bravo", "type": "t", "facts": [second], "keywords": [], "invariants": []},
    ]
    p.generator.edges = [{"source": "a", "type": "precedes", "target": "b", "quote": first}]
    doc_id = p.upload(doc(first, second))
    p.run()
    assert p.one("select state from relations") == "Active"
    delete_document(SqlIntakeUnitOfWork(db), doc_id)
    p.run()
    assert {r.state for r in p.q("select state from nodes")} == {"Retired"}
    assert p.one("select state from relations") == "Retired"
    assert p.one("select state from documents") == "Deleted"


def test_delete_keeps_node_shared_with_another_document(db):  # case 10
    p = Pipeline(db)  # judge says "same": the second document's draft merges into the first's node
    keep = p.upload(doc(A, "Closing remark one."))
    p.run()
    gone = p.upload(doc(A, "Closing remark two."))
    p.run()
    node = "select data -> 'facts' from nodes where state = 'Active' and data -> 'facts' @> cast(:f as jsonb)"
    assert len(p.one(node, f=f'[{{"text": "{A}"}}]')) == 2
    delete_document(SqlIntakeUnitOfWork(db), gone)
    p.run()
    facts = p.one(node, f=f'[{{"text": "{A}"}}]')
    assert [f["provenance"][0]["document_id"] for f in facts] == [keep]


def test_delete_while_building_cancels_batch_and_discards_open_drafts(db):  # case 11
    p = Pipeline(db)
    p.scorer.down = True
    doc_id = p.upload(doc(A, B))
    p.run()
    delete_document(SqlIntakeUnitOfWork(db), doc_id)
    p.run()  # the deletion is delivered while the verifications wait in backoff
    assert p.one("select state from batches") == "Cancelled"
    assert {r.state for r in p.q("select state from node_drafts")} == {"Discarded"}

    p.scorer.down = False  # the retried verifications now find Discarded drafts and do nothing
    with db.begin() as conn:
        conn.execute(text("update outbox set next_attempt_at = now()"))
    p.run()
    assert {r.state for r in p.q("select state from node_drafts")} == {"Discarded"}
    assert p.one("select count(*) from nodes") == 0
    with pytest.raises(Rejected, match="already deleted"):
        delete_document(SqlIntakeUnitOfWork(db), doc_id)
