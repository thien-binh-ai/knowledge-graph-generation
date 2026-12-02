"""T4 (start batch, generate), T5 (verify), T6 (veto), T7 (revise, hold out) through the worker handlers."""

import pytest
from sqlalchemy import text

from kg.construction.application.verify_node_draft import verify_node_draft
from kg.construction.domain.batch import ConstructionBatch
from kg.construction.infrastructure.sql_repositories import SqlConstructionUnitOfWork
from kg.shared.errors import Rejected
from tests.fakes import FakeGenerator, Pipeline, fake_llm

DOC = b"The login timeout is at most 5 s. Sessions expire daily."


def node(name, fact, key=None, **kw):
    return {"key": key or name, "name": name, "type": "concept", "facts": [fact], "keywords": [], "invariants": [], **kw}


def due_now(p):
    with p.db.begin() as conn:
        conn.execute(text("update outbox set next_attempt_at = now()"))


def test_upload_to_committed_nodes(db):  # case 4, case 12, case 25, case 37 end to end
    p = Pipeline(db)
    doc_id = p.upload(DOC)
    p.run()
    assert p.one("select state from documents where id = :d", d=doc_id) == "Built"
    assert p.one("select state from batches") == "Closed"
    assert sorted(r.state for r in p.q("select state from node_drafts")) == ["Accepted", "Accepted"]
    assert p.one("select count(*) from nodes where state = 'Active'") == 2
    assert "NoRevisionNeeded" in p.events()  # 0 critiques


PARAPHRASE = "At most 5 s is the login timeout."  # not verbatim, so the critic must run BERTScore on it


def test_batch_uses_the_active_prompt_and_drafts_wait_in_generated(db):
    p = Pipeline(db, generator=FakeGenerator(nodes=[node("Login timeout", PARAPHRASE)]))
    p.scorer.down = True  # verification cannot run, so the batch stays Running with Generated drafts
    doc_id = p.upload(DOC)
    p.run()
    assert p.one("select state from documents where id = :d", d=doc_id) == "Building"
    assert p.one("select state || ':' || prompt_version from batches") == "Running:1"
    assert {r.state for r in p.q("select state from node_drafts")} == {"Generated"}
    assert p.generator.calls[0][1].startswith("You are Agent 1")


def test_second_running_batch_rejected_by_partial_unique_index(db):
    with SqlConstructionUnitOfWork(db) as uow:
        uow.batches.save(ConstructionBatch.start("01900000-0000-7000-8000-000000000001", "01900000-0000-7000-8000-0000000000d1", 1, [], 1))
    with pytest.raises(Rejected, match="already running"):
        with SqlConstructionUnitOfWork(db) as uow:
            uow.batches.save(ConstructionBatch.start("01900000-0000-7000-8000-000000000002", "01900000-0000-7000-8000-0000000000d1", 1, [], 1))


def test_zero_drafts_settles_at_once(db):  # C6 quantity
    p = Pipeline(db, generator=FakeGenerator(nodes=[]))
    doc_id = p.upload(DOC)
    p.run()
    assert p.one("select state from batches") == "Closed"
    assert p.one("select state from documents where id = :d", d=doc_id) == "Built"


def test_model_outage_does_not_consume_the_attempt_and_redelivery_is_idempotent(db):  # case 17
    p = Pipeline(db, generator=FakeGenerator(nodes=[node("Login timeout", PARAPHRASE)]))
    p.scorer.down = True
    p.upload(b"The login timeout is at most 5 s.")
    p.run()
    draft_id = str(p.one("select id from node_drafts"))
    assert p.one("select jsonb_array_length(data -> 'attempts') from node_drafts") == 1
    assert p.one("select attempts from outbox where name = 'NodeDraftGenerated'") == 1

    p.scorer.down = False
    due_now(p)
    p.run()
    assert p.one("select state from node_drafts") == "Accepted"
    with pytest.raises(Rejected, match="final"):  # a late duplicate delivery changes nothing
        verify_node_draft(SqlConstructionUnitOfWork(db), p.critic, draft_id, 1)


def test_contradiction_veto_through_the_critic(db):  # case 48 with the real Critic
    p = Pipeline(db, llm=fake_llm(contradiction="draft says >= 5 s, passage says <= 5 s"))
    # the draft states a rule of its own (an invariant): the veto checks it against the passage. A draft of
    # verbatim facts alone skips the veto (tests/unit/construction/test_veto_skip.py).
    drafted = node("Login timeout", "The login timeout is at most 5 s.", invariants=["timeout >= 5 s"])
    p.generator.nodes = [drafted]
    p.generator.revisions = [drafted] * 2
    p.upload(b"The login timeout is at most 5 s.")
    p.run()
    attempts = p.one("select data -> 'attempts' from node_drafts")
    assert [a["critique"]["kind"] for a in attempts] == ["contradiction"] * 3
    assert attempts[0]["p"] == 1.0 and attempts[0]["r"] == 1.0  # the score passed; the veto rejected it
    assert p.one("select state from node_drafts") == "HeldOut"


def test_unsupported_when_no_passage_matches(db):  # case 15 with the real Critic
    p = Pipeline(db)
    p.generator.nodes = [node("Quantum", "Quantum flux capacitors hum loudly.")]
    p.generator.revisions = [node("Quantum", "Quantum flux capacitors hum loudly.")] * 2
    p.upload(DOC)
    p.run()
    attempts = p.one("select data -> 'attempts' from node_drafts")
    assert attempts[0]["critique"]["kind"] == "unsupported" and attempts[0]["span"] is None


def test_revision_carries_the_critique_under_the_same_system_prompt(db):  # case 19
    p = Pipeline(db)
    p.generator.nodes = [node("Login timeout", "The login timeout is at most 5 s on weekends and holidays too.")]
    p.generator.revisions = [node("Login timeout", "The login timeout is at most 5 s.")]
    p.upload(b"The login timeout is at most 5 s.")
    p.run()
    kinds = [c[0] for c in p.generator.calls]
    assert kinds == ["generate", "revise"]
    assert p.generator.calls[1][1] == p.generator.calls[0][1]  # same system prompt version
    assert p.generator.calls[1][2]["kind"] == "low precision"  # critique in the attempt input
    assert p.one("select state from node_drafts") == "Accepted"
    assert p.one("select jsonb_array_length(data -> 'attempts') from node_drafts") == 2


def test_three_failures_hold_out_and_keep_the_batch_open(db):  # case 16
    p = Pipeline(db)
    bad = node("Login timeout", "The login timeout is at most 5 s on weekends and holidays too.")
    p.generator.nodes, p.generator.revisions = [bad], [bad, bad]
    doc_id = p.upload(b"The login timeout is at most 5 s.")
    p.run()
    assert p.one("select state from node_drafts") == "HeldOut"
    assert p.one("select count(*) from nodes") == 0  # not committed
    assert p.one("select state from batches") == "Running"  # HeldOut is not terminal: waits for review
    assert p.one("select state from documents where id = :d", d=doc_id) == "Building"


def test_edge_to_a_node_the_agent_looked_up_itself(db, monkeypatch):  # harness: node:<id> outside `existing`
    from kg.graph.public import GraphQueries
    from tests.fakes import FakeJudge
    p = Pipeline(db, judge=FakeJudge(False))
    p.upload(b"The scholarship fund is at least 8% of tuition.")
    p.run()
    fund = p.one("select id from nodes where state = 'Active'")
    p.generator.nodes = [{"key": "c", "name": "council", "type": "Council", "facts": ["The council awards it."],
                          "keywords": [], "invariants": []}]
    p.generator.edges = lambda passages, existing: [{"source": "c", "type": "awards", "target": f"node:{fund}"}]
    monkeypatch.setattr(GraphQueries, "nearest_active_roots", lambda self, v, k: [])  # fund is not in `existing`
    p.upload(b"The council awards it.", "b.txt")
    p.run()
    assert p.one("select count(*) from edge_drafts where data -> 'target' ->> 'node_id' = :n", n=str(fund)) == 1


def test_parallel_dispatch_lanes_reach_the_same_graph(db):  # KG_WORKER_CONCURRENCY > 1
    import threading

    from kg.shared import outbox

    text_ = b"The login timeout is 5 s. The upload limit is 10 MB. Sessions expire after 30 minutes."
    serial = Pipeline(db)
    serial.upload(text_)
    serial.run()
    expected = serial.q("select data ->> 'name' as name from nodes where state = 'Active' order by 1")
    from tests.conftest import _RESET
    with db.begin() as conn:
        conn.execute(text(_RESET))

    p = Pipeline(db)
    p.upload(text_)
    errors = []

    def lane():
        try:
            for _ in range(500):
                if outbox.dispatch_once(db, p.handlers, limit=1) == 0 and not p.one(
                        "select count(*) from outbox where delivered_at is null"):
                    return
        except Exception as e:  # noqa: BLE001
            errors.append(e)

    lanes = [threading.Thread(target=lane) for _ in range(4)]
    for t in lanes:
        t.start()
    for t in lanes:
        t.join()
    p.run()  # anything a lost optimistic-lock race left for retry
    assert not errors
    assert p.q("select data ->> 'name' as name from nodes where state = 'Active' order by 1") == expected
    assert p.one("select count(*) from outbox where delivered_at is null") == 0


def test_settle_with_open_drafts_is_rejected_without_loading_them(db, monkeypatch):
    from kg.construction.application.settle_batch import settle_batch
    from kg.construction.infrastructure.sql_repositories import SqlNodeDraftRepository
    p = Pipeline(db, generator=FakeGenerator(nodes=[node("Login timeout", PARAPHRASE)]))
    p.scorer.down = True  # a paraphrased fact needs BERTScore, so the draft stays Generated
    p.upload(DOC)
    p.run()
    batch_id = p.one("select id::text from batches")
    uow = SqlConstructionUnitOfWork(db)
    with uow:
        assert uow.node_drafts.any_open(batch_id) and not uow.edge_drafts.any_open(batch_id)
    monkeypatch.setattr(SqlNodeDraftRepository, "for_batch", lambda *a: pytest.fail("drafts loaded"))
    with pytest.raises(Rejected, match="drafts open"):
        settle_batch(SqlConstructionUnitOfWork(db), batch_id)
