"""T8 (create), T9 (merge, union-find, serialised writer), T11 (relations follow merges) against Postgres."""

import threading

import pytest
from sqlalchemy import text

from kg.graph.application.commit_node import commit_node, reconcile_relations
from kg.graph.application.link_relation import link_relation
from kg.graph.infrastructure.sql_repositories import GRAPH_LOCK, SqlGraphUnitOfWork
from kg.semantic.fakes import FakeEmbedder
from kg.shared.errors import Rejected
from kg.shared.ids import new_id
from tests.fakes import FakeJudge, Pipeline

DOC = "01900000-0000-7000-8000-0000000000d1"


def accepted(name, *facts, verification="agent", doc=DOC):
    return {"draft_id": new_id(), "batch_id": new_id(), "document_id": doc, "version": 1,
            "verification": verification, "passage_ids": [new_id()], "name": name, "type": "concept",
            "facts": list(facts), "keywords": [name.lower()], "invariants": []}


def commit(db, event, judge=None):
    return commit_node(SqlGraphUnitOfWork(db, "fake-bow"), FakeEmbedder(), judge or FakeJudge(), event)


def edge(source, target, type="uses"):
    return {"edge_id": new_id(), "source_node": source, "type": type, "target_node": target,
            "document_id": DOC, "version": 1, "passage_ids": [new_id()]}


SESSION = "A session stores the login state of a user."


def test_no_close_root_creates_a_node_once(db):  # case 25, D6
    p = Pipeline(db)
    event = accepted("User session", SESSION)
    node_id = commit(db, event)
    assert p.one("select state from nodes where id = :i", i=node_id) == "Active"
    assert p.one("select embedding is not null from nodes")
    with pytest.raises(Rejected, match="already committed"):
        commit(db, event)
    assert p.one("select count(*) from nodes") == 1


def test_confirmed_match_absorbs_and_re_embeds(db):  # case 26
    p = Pipeline(db)
    root = commit(db, accepted("Session", SESSION))
    before = p.one("select embedding::text from nodes")
    same = commit(db, accepted("User session", SESSION, "A session expires after one day."))
    assert same == root and p.one("select count(*) from nodes") == 1
    assert p.one("select jsonb_array_length(data -> 'facts') from nodes") == 3
    assert p.one("select data -> 'aliases' from nodes") == ["User session"]
    assert p.one("select embedding::text from nodes") != before


def test_judge_says_different_creates_a_node(db):  # case 27
    p = Pipeline(db)
    commit(db, accepted("Session", SESSION))
    judge = FakeJudge(False)
    commit(db, accepted("Session token", SESSION), judge)
    assert judge.calls and p.one("select count(*) from nodes") == 2


def test_several_confirmed_matches_merge_into_the_highest_cosine_root(db):  # C13 sweep
    p = Pipeline(db)
    a = commit(db, accepted("Session", SESSION))
    b = commit(db, accepted("Login session", SESSION + " It ends at logout."), FakeJudge(False))
    root = commit(db, accepted("Session", SESSION))  # closest to a
    assert root == a
    assert p.one("select state || ':' || merged_into from nodes where id = :b", b=b) == f"Merged:{a}"
    assert p.one("select jsonb_array_length(data -> 'facts') from nodes where id = :b", b=b) == 0


def test_concurrent_commits_of_one_concept_make_one_node(db):  # case 28, D5
    p = Pipeline(db)
    barrier, errors = threading.Barrier(2), []

    def run(name):
        barrier.wait()
        try:
            commit(db, accepted(name, SESSION))
        except Exception as e:  # noqa: BLE001
            errors.append(e)

    threads = [threading.Thread(target=run, args=(n,)) for n in ("Session", "User session")]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert errors == []
    assert p.one("select count(*) from nodes") == 1
    assert p.one("select count(distinct node_id) from committed_drafts") == 1


def test_find_resolves_and_compresses_the_path(db):  # case 30
    a = commit(db, accepted("Alpha", "Alpha is the first letter."))
    b = commit(db, accepted("Beta", "Beta is the second letter."))
    c = commit(db, accepted("Gamma", "Gamma is the third letter."))
    with SqlGraphUnitOfWork(db) as uow:
        na, nb, nc = (uow.nodes.get(i) for i in (a, b, c))
        na.merge_into(nb)
        uow.nodes.save(na)
        uow.nodes.save(nb)
    with SqlGraphUnitOfWork(db) as uow:
        nb, nc = uow.nodes.get(b), uow.nodes.get(c)
        nb.merge_into(nc)
        uow.nodes.save(nb)
        uow.nodes.save(nc)
    with SqlGraphUnitOfWork(db) as uow:
        assert uow.nodes.find(a) == c
        assert uow.nodes.get(a).merged_into == c  # compressed
        assert sorted(uow.nodes.members(c)) == sorted([a, b, c])


def test_link_resolves_merged_ends_and_merge_retires_self_loop(db):  # cases 30, 35
    p = Pipeline(db)
    a = commit(db, accepted("Alpha", "Alpha is the first letter."))
    b = commit(db, accepted("Beta", "Beta is the second letter."))
    link_relation(SqlGraphUnitOfWork(db), edge(a, b))
    with SqlGraphUnitOfWork(db) as uow:
        na, nb = uow.nodes.get(a), uow.nodes.get(b)
        na.merge_into(nb)
        uow.nodes.save(na)
        uow.nodes.save(nb)
    reconcile_relations(SqlGraphUnitOfWork(db), a, b)
    assert p.one("select state from relations") == "Retired"
    with pytest.raises(Rejected, match="self-loop"):  # a later edge to A resolves to B → self-loop
        link_relation(SqlGraphUnitOfWork(db), edge(a, b))


def test_merge_turns_two_relations_into_one_with_both_provenances(db):  # P10 duplicate triple
    p = Pipeline(db)
    a = commit(db, accepted("Alpha", "Alpha is the first letter."))
    a2 = commit(db, accepted("Alef", "Alef is a first letter too."))
    b = commit(db, accepted("Beta", "Beta is the second letter."))
    link_relation(SqlGraphUnitOfWork(db), edge(a, b))
    link_relation(SqlGraphUnitOfWork(db), edge(a2, b))
    with SqlGraphUnitOfWork(db) as uow:
        n2, n1 = uow.nodes.get(a2), uow.nodes.get(a)
        n2.merge_into(n1)
        uow.nodes.save(n2)
        uow.nodes.save(n1)
    reconcile_relations(SqlGraphUnitOfWork(db), a2, a)
    rows = p.q("select state, jsonb_array_length(data -> 'provenance') as n from relations order by state")
    assert [(r.state, r.n) for r in rows] == [("Active", 2), ("Retired", 1)]


def test_one_judge_call_per_commit_even_with_several_candidates(db):
    commit(db, accepted("Session", SESSION))
    commit(db, accepted("Session", SESSION), FakeJudge(False))  # a second, identical root: two candidates
    judge = FakeJudge(False)
    commit(db, accepted("User session", SESSION), judge)
    assert len(judge.calls) == 2 and judge.batches == 1


def test_the_judge_runs_without_holding_the_graph_lock(db):  # commits judge in parallel
    commit(db, accepted("User session", SESSION), FakeJudge(False))
    held = []

    class LockProbe(FakeJudge):
        def matches(self, candidate, nodes):
            with db.connect() as conn:  # the graph lock is free if another transaction can take it now
                held.append(not conn.execute(text("select pg_try_advisory_xact_lock(:k)"), {"k": GRAPH_LOCK}).scalar())
            return super().matches(candidate, nodes)

    commit(db, accepted("User session", SESSION), LockProbe(True))
    assert held and not any(held)


def test_a_node_committed_while_the_judge_thinks_is_judged_under_the_lock(db):  # no stale decision
    first = commit(db, accepted("User session", SESSION), FakeJudge(False))
    asked = []

    class SlowJudge(FakeJudge):
        def matches(self, candidate, nodes):
            asked.append(sorted(n.id for n in nodes))
            if len(asked) == 1:  # meanwhile another draft of the same concept is committed, by another lane
                other = threading.Thread(target=commit, args=(db, accepted("User session", SESSION + " Expires."),
                                                              FakeJudge(False)))
                other.start()
                other.join(timeout=10)
                assert not other.is_alive(), "the other commit waited: the judge held the graph lock"
            return super().matches(candidate, nodes)

    commit(db, accepted("User session", SESSION), SlowJudge(False))
    assert len(asked) == 2 and first in asked[0] and len(asked[1]) == 1 and first not in asked[1]


def test_no_judge_call_is_made_while_the_graph_lock_is_held(db):  # a slow LLM call must not stall every commit
    commit(db, accepted("User session", SESSION), FakeJudge(False))
    held = []

    class Racing(FakeJudge):
        """Each call commits another draft of the same concept first, so the graph changes under every judge."""
        def matches(self, candidate, nodes):
            with db.connect() as conn:
                held.append(not conn.execute(text("select pg_try_advisory_xact_lock(:k)"), {"k": GRAPH_LOCK}).scalar())
            if len(held) <= 2:
                t = threading.Thread(target=commit, args=(db, accepted("User session", SESSION + f" v{len(held)}."),
                                                          FakeJudge(False)))
                t.start()
                t.join(timeout=10)
                assert not t.is_alive()
            return super().matches(candidate, nodes)

    commit(db, accepted("User session", SESSION), Racing(False))
    assert len(held) >= 3 and not any(held)  # judged again after each change, never under the lock


def test_the_judge_reads_the_documents_own_abbreviations(db):
    fact = "Level 3 amounts under the GP are set on the advice of the GBC."
    commit(db, accepted("Grant level 3 (GP)", fact), FakeJudge(False))
    given = []

    class Recording(FakeJudge):
        def matches(self, candidate, nodes, terms=None):
            given.append(terms)
            return super().matches(candidate, nodes)

    glossary = [{"id": "g1", "position": 0, "text": "List of abbreviations GP Grant Plan GBC Grant Board Council QA Quality Area"}]
    event = accepted("Grant level 3 (GP)", fact)
    commit_node(SqlGraphUnitOfWork(db, "fake-bow"), FakeEmbedder(), Recording(True), event,
                document_text=lambda doc, version: glossary)
    assert given == [{"GP": "Grant Plan", "GBC": "Grant Board Council"}]  # only the ones that occur, not QA


class NeverCalled:
    def matches(self, candidate, nodes, terms=None):
        raise AssertionError("the judge must not run for a known node")


def test_known_node_is_joined_without_the_judge(db):  # cache: same name and type as an Active node
    from kg.graph.public import GraphQueries
    p = Pipeline(db)
    root = commit(db, accepted("User Session", SESSION))
    assert GraphQueries(db).active_by_name("  user   session ", "Concept") == root
    assert GraphQueries(db).active_by_name("User Session", "rule") is None
    joined = commit(db, {**accepted("User Session", "A session expires after one day."), "known_node_id": root},
                    NeverCalled())
    assert joined == root and p.one("select count(*) from nodes") == 1
    assert p.one("select jsonb_array_length(data -> 'facts') from nodes") == 2


def test_known_node_mention_without_facts_is_linked(db):  # an empty draft once stayed uncommitted, edges stuck
    p = Pipeline(db)
    root = commit(db, accepted("User Session", SESSION))
    mention = {**accepted("User Session"), "known_node_id": root, "keywords": ["login"]}
    assert commit(db, mention, NeverCalled()) == root
    assert p.one("select count(*) from committed_drafts where draft_id = cast(:d as uuid)", d=mention["draft_id"]) == 1
    assert p.one("select jsonb_array_length(data -> 'facts') from nodes") == 1  # no fact added
    assert "login" in p.one("select data -> 'keywords' from nodes")
    assert "FactsAbsorbed" in p.events()  # what releases the edges drafted to the mention
