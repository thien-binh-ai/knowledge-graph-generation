from sqlalchemy import Connection, text

from kg.construction.domain import edge_draft, node_draft
from kg.construction.domain.agent1_prompt import Agent1Prompt, PromptVersion
from kg.construction.domain.batch import ConstructionBatch
from kg.construction.domain.edge_draft import EdgeDraft
from kg.construction.domain.node_draft import NodeDraft
from kg.shared import persist
from kg.shared.errors import Rejected, UniqueViolation
from kg.shared.uow import UnitOfWork


class _Repo:
    def __init__(self, conn: Connection):
        self._conn = conn

    def _rows(self, sql: str, **params):
        return self._conn.execute(text(sql), params).all()


class SqlBatchRepository(_Repo):
    def _load(self, r) -> ConstructionBatch:
        return ConstructionBatch(str(r.id), str(r.document_id), r.version_number, r.data["passage_ids"],
                                 r.prompt_version, r.state, r.data["critiques"], r.version)

    def get(self, id):
        rows = self._rows("select * from batches where id = :id", id=id)
        return rows and self._load(rows[0]) or None

    def running_for(self, document_id):
        rows = self._rows("select * from batches where document_id = :d and state = 'Running'", d=document_id)
        return rows and self._load(rows[0]) or None

    def oldest_settled(self):
        rows = self._rows("select * from batches where state = 'Settled' order by id limit 1")
        return rows and self._load(rows[0]) or None

    def save(self, b):
        try:
            persist.save(self._conn, "batches", b, {
                "document_id": b.document_id, "version_number": b.version_number, "state": b.state,
                "prompt_version": b.prompt_version, "data": {"passage_ids": b.passage_ids, "critiques": b.critiques},
            })
        except UniqueViolation as e:
            if e.constraint != "batches_one_running":
                raise
            raise Rejected("a batch is already running for this document") from None


class SqlNodeDraftRepository(_Repo):
    def _load(self, r) -> NodeDraft:
        d = r.data
        return NodeDraft(str(r.id), str(r.batch_id), d["document_id"], d["version_number"], r.state, d["attempts"],
                         d["reviewer"], d["reviewed_at"], r.version, scope=d.get("scope", []))

    def get(self, id):
        rows = self._rows("select * from node_drafts where id = :id", id=id)
        return rows and self._load(rows[0]) or None

    def for_batch(self, batch_id):
        return [self._load(r) for r in self._rows("select * from node_drafts where batch_id = :b order by id", b=batch_id)]

    def any_open(self, batch_id):
        return bool(self._rows("select 1 from node_drafts where batch_id = :b and state <> all(:t) limit 1",
                               b=batch_id, t=sorted(node_draft.TERMINAL)))

    def save(self, d):
        persist.save(self._conn, "node_drafts", d, {"batch_id": d.batch_id, "state": d.state, "data": d.to_data()})


class SqlEdgeDraftRepository(_Repo):
    def _load(self, r) -> EdgeDraft:
        d = r.data
        return EdgeDraft(str(r.id), str(r.batch_id), d["document_id"], d["version_number"], r.state,
                         d["source"], d["target"], d["type"], d["attempts"], r.version, scope=d.get("scope", []),
                         quote=d.get("quote", ""), passage_id=d.get("passage_id"))

    def get(self, id):
        rows = self._rows("select * from edge_drafts where id = :id", id=id)
        return rows and self._load(rows[0]) or None

    def for_batch(self, batch_id):
        return [self._load(r) for r in self._rows("select * from edge_drafts where batch_id = :b order by id", b=batch_id)]

    def any_open(self, batch_id):
        return bool(self._rows("select 1 from edge_drafts where batch_id = :b and state <> all(:t) limit 1",
                               b=batch_id, t=sorted(edge_draft.TERMINAL)))

    def with_endpoint(self, draft_id):
        return [self._load(r) for r in self._rows(
            "select * from edge_drafts where source_draft = :d or target_draft = :d order by id", d=draft_id)]

    def save(self, e):
        persist.save(self._conn, "edge_drafts", e, {
            "batch_id": e.batch_id, "state": e.state,
            "source_draft": e.source["draft_id"], "target_draft": e.target["draft_id"],
            "data": {"document_id": e.document_id, "version_number": e.version_number, "source": e.source,
                     "target": e.target, "type": e.type, "attempts": e.attempts, "scope": e.scope,
                     "quote": e.quote, "passage_id": e.passage_id},
        })


class SqlPromptRepository(_Repo):
    def get(self):
        version = self._conn.execute(text("select version from agent1_prompt where id = 'agent1'")).scalar_one()
        versions = [PromptVersion(r.number, r.text, r.rules, r.state, r.batch_id and str(r.batch_id), r.regression)
                    for r in self._rows("select * from prompt_versions order by number")]
        return Agent1Prompt(versions, version)

    def save(self, p):
        persist.save(self._conn, "agent1_prompt", p, {})  # optimistic lock on the singleton (D4); writes its events
        for v in sorted(p.versions, key=lambda v: v.number):  # the old Active is demoted before the new one is promoted
            self._conn.execute(text(
                "insert into prompt_versions (number, state, text, rules, batch_id, regression) "
                "values (:n, :s, :t, :ru, :b, :re) "
                "on conflict (number) do update set state = excluded.state, regression = excluded.regression"
            ), {"n": v.number, "s": v.state, "t": v.text, "ru": persist.bind(v.rules), "b": v.batch_id,
                "re": persist.bind(v.regression)})


class SqlConstructionUnitOfWork(UnitOfWork):
    def _bind(self, conn: Connection) -> None:
        self.batches = SqlBatchRepository(conn)
        self.node_drafts = SqlNodeDraftRepository(conn)
        self.edge_drafts = SqlEdgeDraftRepository(conn)
        self.prompt = SqlPromptRepository(conn)
