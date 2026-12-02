"""T10 (review), T11 (edges), T12 (settle, propose, regression) through the worker handlers."""

import pytest
from sqlalchemy import text

from kg.construction.application.review_held_out import approve_held_out, discard_held_out
from kg.construction.application.run_regression import run_regression
from kg.construction.infrastructure.sql_repositories import SqlConstructionUnitOfWork
from kg.graph.application.link_relation import link_relation
from kg.graph.infrastructure.sql_repositories import SqlGraphUnitOfWork
from kg.graph.public import GraphQueries
from kg.intake.public import IntakeQueries
from kg.shared.errors import Rejected
from tests.fakes import FakeJudge, Pipeline, fake_llm

LOGIN = "The login service uses the token store."
STORE = "The token store keeps session tokens."
BAD = "The token store keeps session tokens forever and also on paper in the basement."


def node(key, name, fact):
    return {"key": key, "name": name, "type": "component", "facts": [fact], "keywords": [], "invariants": []}


def edge_pipeline(db, store_fact=STORE, store_revisions=(), **kw):
    p = Pipeline(db, judge=FakeJudge(False), **kw)
    p.generator.nodes = [node("a", "Login service", LOGIN), node("b", "Token store", store_fact)]
    p.generator.edges = [{"source": "a", "type": "Uses", "target": "b", "quote": LOGIN}]
    p.generator.revisions = list(store_revisions)
    return p


def held_out_id(p) -> str:
    return str(p.one("select id from node_drafts where state = 'HeldOut'"))


# T10
def test_approve_held_out_commits_human_verified(db):  # case 21
    p = edge_pipeline(db, store_fact=BAD, store_revisions=[node("b", "Token store", BAD)] * 2)
    p.upload(f"{LOGIN} {STORE}".encode())
    p.run()
    approve_held_out(SqlConstructionUnitOfWork(db), held_out_id(p), "ann", {"facts": [STORE]})
    p.run()
    assert p.one("select verification from nodes where data ->> 'name' = 'Token store'") == "human"
    assert p.one("select state from batches") == "Closed"  # batch settles once the review is done
    assert p.one("select count(*) from relations where state = 'Active'") == 1


def test_two_reviewers_first_wins(db):  # case 24
    p = edge_pipeline(db, store_fact=BAD, store_revisions=[node("b", "Token store", BAD)] * 2)
    p.upload(f"{LOGIN} {STORE}".encode())
    p.run()
    draft_id = held_out_id(p)
    with SqlConstructionUnitOfWork(db) as uow:
        first = uow.node_drafts.get(draft_id)
    with SqlConstructionUnitOfWork(db) as uow:
        second = uow.node_drafts.get(draft_id)
    first.approve("ann")
    second.discard("bob")
    with SqlConstructionUnitOfWork(db) as uow:
        uow.node_drafts.save(first)
    with pytest.raises(Rejected, match="concurrent change"):
        with SqlConstructionUnitOfWork(db) as uow:
            uow.node_drafts.save(second)
    with pytest.raises(Rejected, match="already committed"):  # a later attempt sees the decision
        discard_held_out(SqlConstructionUnitOfWork(db), draft_id, "bob")


def test_discard_held_out_drops_its_edges(db):  # cases 22, 33
    p = edge_pipeline(db, store_fact=BAD, store_revisions=[node("b", "Token store", BAD)] * 2)
    p.upload(f"{LOGIN} {STORE}".encode())
    p.run()
    assert p.one("select state from edge_drafts") == "Proposed"
    discard_held_out(SqlConstructionUnitOfWork(db), held_out_id(p), "ann")
    p.run()
    assert p.one("select state from edge_drafts") == "Dropped"
    assert p.one("select state from batches") == "Closed"


# T11
def test_edge_linked_when_both_endpoints_committed(db):  # case 31
    p = edge_pipeline(db)
    p.upload(f"{LOGIN} {STORE}".encode())
    p.run()
    assert p.one("select state from edge_drafts") == "Accepted"
    rel = p.q("select r.type, s.data ->> 'name' as s, t.data ->> 'name' as tgt from relations r "
              "join nodes s on s.id = r.source join nodes t on t.id = r.target")
    assert [(r.s, r.type, r.tgt) for r in rel] == [("Login service", "uses", "Token store")]


def test_rejected_edge_withdrawn_with_a_quote_is_dropped(db):  # phase 5
    p = edge_pipeline(db, llm=fake_llm(edge_supported=False))
    p.generator.debate = [lambda tools: tools.call("search_passages", {"query": STORE}) and
                          {"decision": "withdraw", "quote": STORE, "passage": 1, "reason": "it only keeps tokens"}]
    p.upload(f"{LOGIN} {STORE}".encode())
    p.run()
    assert p.one("select state from edge_drafts") == "Dropped"
    review = p.one("select data -> 'attempts' -> -1 -> 'review' from edge_drafts")
    assert [h["actor"] for h in review] == ["critic", "generator"]  # history kept, not dropped silently
    assert p.one("select count(*) from relations") == 0
    assert p.one("select state from batches") == "Closed"


def test_rejected_edge_defended_without_a_new_quote_needs_review(db):  # phase 5
    p = edge_pipeline(db, llm=fake_llm(edge_supported=False))
    p.generator.debate = [{"decision": "defend", "quote": LOGIN, "passage": 0}]  # the critic has read passage 0
    p.upload(f"{LOGIN} {STORE}".encode())
    p.run()
    assert p.one("select state from edge_drafts") == "NeedsReview"
    assert p.one("select count(*) from relations") == 0
    assert p.one("select state from batches") == "Closed"  # NeedsReview is final for the batch


def test_same_triple_from_another_document_adds_provenance(db):  # case 34, idempotent link
    p = Pipeline(db)  # judge says "same": doc 2's nodes merge into doc 1's
    p.generator.nodes = [node("a", "Login service", LOGIN), node("b", "Token store", STORE)]
    p.generator.edges = [{"source": "a", "type": "uses", "target": "b", "quote": LOGIN}]
    p.upload(f"{LOGIN} {STORE}".encode(), "one.txt")
    p.run()
    # the second document's ends are merged nodes, so its edge is reviewed: Agent 1 defends it on a passage it read
    p.generator.debate = [lambda tools: tools.call("read_passages", {"passage": 0, "before": 0, "after": 0}) and
                          {"decision": "defend", "quote": LOGIN, "passage": 0}]
    p.upload(f"{LOGIN} {STORE} Unrelated closing line.".encode(), "two.txt")
    p.run()
    assert p.one("select count(*) from relations") == 1
    assert p.one("select jsonb_array_length(data -> 'provenance') from relations") == 2
    assert "RelationProvenanceAdded" in p.events()

    accepted = p.q("select payload from outbox where name = 'EdgeDraftAccepted' order by id")[0].payload
    with pytest.raises(Rejected, match="already linked"):
        link_relation(SqlGraphUnitOfWork(db), accepted)


# T12
def critiqued_pipeline(db, llm=None):
    """One draft fails once then passes, so the batch has 1 critique."""
    p = Pipeline(db, llm=llm)
    p.generator.nodes = [node("b", "Token store", BAD)]
    p.generator.revisions = [node("b", "Token store", STORE)]
    return p


def test_critiques_become_a_candidate_that_activates_after_regression(db):  # cases 36, 41
    p = critiqued_pipeline(db)
    p.upload(STORE.encode())
    p.run()
    versions = p.q("select number, state, regression from prompt_versions order by number")
    assert [(v.number, v.state) for v in versions] == [(1, "Superseded"), (2, "Active")]
    assert versions[1].regression == {"sample_size": 1, "active_rate": 100.0, "candidate_rate": 100.0}
    assert p.one("select prompt_version from batches") == 1  # the batch kept its prompt

    nodes_before = p.q("select id from nodes")
    p.upload(LOGIN.encode(), "next.txt")
    p.run()
    assert p.one("select prompt_version from batches order by id desc limit 1") == 2  # next batch uses it
    # accepted nodes are not rebuilt; one drafted again by name may gain facts (the known-node cache)
    assert set(nodes_before) <= set(p.q("select id from nodes where state = 'Active'"))


def test_candidate_that_regresses_is_rolled_back(db):  # case 39
    def llm_reply(system, user):
        from kg.construction.infrastructure.critic import _PROMPT
        if system == _PROMPT:
            return {"prompt": "BAD prompt", "rules": []}
        return fake_llm().reply(system, user)

    from kg.semantic.fakes import FakeLlm
    p = critiqued_pipeline(db, llm=FakeLlm(reply=llm_reply))
    p.upload(STORE.encode())
    p.run()
    rows = p.q("select number, state, regression from prompt_versions order by number")
    assert [(r.number, r.state) for r in rows] == [(1, "Active"), (2, "RolledBack")]
    assert rows[1].regression["candidate_rate"] == 0.0


def test_next_proposal_waits_for_the_current_candidate(db):  # case 40
    p = critiqued_pipeline(db)
    regression = p.handlers.pop("PromptRevisionProposed")
    p.upload(STORE.encode())
    p.run()
    p.generator.nodes = [node("a", "Login service", LOGIN + " Twice over.")]
    p.generator.revisions = [node("a", "Login service", LOGIN)]
    p.upload(LOGIN.encode(), "two.txt")
    p.run()
    assert [r.state for r in p.q("select state from batches order by id")] == ["Closed", "Settled"]  # waiting

    p.handlers["PromptRevisionProposed"] = regression
    run_regression(SqlConstructionUnitOfWork(db), GraphQueries(db), IntakeQueries(db), p.generator, p.critic, 2)
    p.run()
    assert [r.state for r in p.q("select state from batches order by id")] == ["Closed", "Closed"]
    assert [r.state for r in p.q("select state from prompt_versions order by number")] == ["Superseded", "Superseded", "Active"]


def test_human_verified_nodes_are_left_out_of_the_sample(db):  # A16, C18 sweep "0 → activate"
    p = Pipeline(db)
    with db.begin() as conn:
        conn.execute(text("insert into nodes values (gen_random_uuid(), 'Active', null, 'human', null, null, "
                          "'{\"name\": \"x\", \"type\": \"t\", \"aliases\": [], \"facts\": [], \"keywords\": [], "
                          "\"invariants\": []}', 1)"))
    assert GraphQueries(db).sample_agent_verified(20) == []
    with SqlConstructionUnitOfWork(db) as uow:
        prompt = uow.prompt.get()
        prompt.propose("01900000-0000-7000-8000-000000000009", "new prompt", [])
        uow.prompt.save(prompt)
    run_regression(SqlConstructionUnitOfWork(db), GraphQueries(db), IntakeQueries(db), p.generator, p.critic, 2)
    assert p.one("select regression ->> 'sample_size' from prompt_versions where number = 2") == "0"
    assert p.one("select state from prompt_versions where number = 2") == "Active"


def test_edges_of_one_passage_block_are_checked_in_one_call(db):  # phase 3
    from kg.construction.infrastructure.critic import _EDGES
    other = "The login service writes the audit log."
    p = edge_pipeline(db)
    p.generator.nodes += [node("c", "Audit log", other)]
    p.generator.edges += [{"source": "a", "type": "writes", "target": "c", "quote": other}]
    p.upload(f"{LOGIN} {STORE} {other}".encode())
    p.run()
    assert sorted(r.state for r in p.q("select state from edge_drafts")) == ["Accepted", "Accepted"]
    assert [s for s, _ in p.llm.calls].count(_EDGES) == 1


def test_edge_without_a_quote_goes_back_once_then_drops(db):  # phase 2
    p = edge_pipeline(db)
    p.generator.edges = [{"source": "a", "type": "uses", "target": "b", "quote": "", "passage": None}]
    p.upload(f"{LOGIN} {STORE}".encode())
    p.run()
    assert p.one("select state from edge_drafts") == "Dropped"
    assert [c[0] for c in p.generator.calls].count("revise_edge") == 1
    assert p.one("select state from batches") == "Closed"


def test_edge_whose_end_was_merged_after_commit_is_checked_on_the_root(db):  # phase 6
    from kg.construction.application.verify_edge_draft import verify_edge_draft
    from kg.construction.domain.edge_draft import EdgeDraft, endpoint
    from kg.graph.domain.knowledge_node import facts_from
    from kg.graph.domain.knowledge_node import KnowledgeNode
    p = edge_pipeline(db)
    p.generator.edges = []
    doc = p.upload(f"{LOGIN} {STORE}".encode())
    p.run()
    login, store = (str(p.one("select id from nodes where data ->> 'name' = :n", n=n)) for n in ("Login service", "Token store"))
    pid = str(p.one("select id from passages where position = 0"))
    with SqlGraphUnitOfWork(db, p.embedder.model_name) as uow:  # a second node, merged into the store afterwards
        twin = KnowledgeNode.create("01a22200-0000-7000-8000-000000000001", None, "Token store copy", "component",
                                    facts_from([STORE], doc, 1, [pid]), [], [], "agent")
        uow.nodes.save(twin)
        twin.merge_into(uow.nodes.get(store))
        uow.nodes.save(twin)
        uow.nodes.save(uow.nodes.get(store))
    batch = str(p.one("select id from batches"))
    e = EdgeDraft.propose("01a22200-0000-7000-8000-000000000002", batch, doc, 1, endpoint(node_id=login),
                          endpoint(node_id=twin.id), "uses", [pid], LOGIN, pid)
    with SqlConstructionUnitOfWork(db) as uow:
        uow.edge_drafts.save(e)
    verify_edge_draft(SqlConstructionUnitOfWork(db), GraphQueries(db), IntakeQueries(db), p.critic, e.id, 1)
    with SqlConstructionUnitOfWork(db) as uow:
        checked = uow.edge_drafts.get(e.id)
    assert checked.target["node_id"] == store and checked.state != "Ready"
