"""Fake agents and a pipeline that runs the real worker handlers against Postgres.

Agent 2 is the real Critic (span retrieval, P/R, veto) over fake models, so its logic is exercised too.
"""

import json
import re

from sqlalchemy import text

from kg.construction.infrastructure import critic as critic_mod
from kg.intake.application.upload_document import upload_document
from kg.intake.infrastructure.sql_repository import SqlIntakeUnitOfWork
from kg.intake.public import IntakeQueries
from kg.semantic.fakes import FakeEmbedder, FakeLlm, FakeScorer
from kg.shared import outbox
from kg.worker import Agents, handlers


def words(s: str) -> list[str]:
    return re.findall(r"\w+", s.lower())


def with_evidence(edge: dict, passages: list[dict]) -> dict:
    """A scripted edge without evidence quotes the first passage that holds its "quote" words (default: the type)."""
    if "passage" in edge:
        return edge
    quote = edge.get("quote") or edge["type"]
    hit = next((p for p in passages if quote.lower() in p["text"].lower()), None)
    return {**edge, "quote": quote, "passage": hit and hit["position"]}


class FakeGenerator:
    """Agent 1. By default one node per passage, facts copied verbatim, no edges.
    Set `nodes`/`edges` to script generate(); `revisions` to script revise()."""

    def __init__(self, nodes=None, edges=None):
        self.nodes, self.edges, self.revisions, self.edge_types = nodes, edges or [], [], []
        self.calls, self.down = [], False

    def generate(self, system_prompt, passages, existing):
        if self.down:
            raise ConnectionError("LLM down")
        self.calls.append(("generate", system_prompt, None))
        if self.nodes is not None:
            nodes = self.nodes(passages, existing) if callable(self.nodes) else self.nodes
            edges = self.edges(passages, existing) if callable(self.edges) else self.edges
            return nodes, [with_evidence(e, passages) for e in edges]
        return [{"key": f"n{p['position']}", "name": " ".join(words(p["text"])[:2]), "type": "concept",
                 "facts": [p["text"]], "keywords": words(p["text"])[:3], "invariants": []} for p in passages], []

    def revise(self, system_prompt, candidate, critique, passages):
        self.calls.append(("revise", system_prompt, critique))
        return self.revisions.pop(0) if self.revisions else candidate

    def revise_edge(self, system_prompt, edge, critique, passages):
        self.calls.append(("revise_edge", system_prompt, critique))
        reply = self.edge_types.pop(0) if self.edge_types else edge["type"]
        return reply if isinstance(reply, dict) else {"type": reply}

    def debate_turn(self, relation, history, tools):
        """Scripted by `debate`: a list of moves (dicts, or callables(tools) → move); none left → no decision."""
        self.calls.append(("debate", None, relation["type"]))
        moves = getattr(self, "debate", [])
        move = moves.pop(0) if moves else None
        return (move(tools) if callable(move) else move), []

    def regenerate(self, system_prompt, name, passages):
        facts = ["invented nonsense"] if "BAD" in system_prompt else [p["text"] for p in passages]
        return {"name": name, "type": "concept", "facts": facts, "keywords": [], "invariants": []}


def fake_llm(contradiction=None, edge_supported=True, confidence="high"):
    def reply(system, user):
        if system == critic_mod._EDGES:  # accept each relation on the generator's own quote, or reject it
            rels = json.loads(user.split("Relations:\n", 1)[1])
            ok = edge_supported() if callable(edge_supported) else edge_supported
            return {"results": [{"id": r["id"], "verdict": "accept" if ok else "reject", "quote": r["generator_quote"],
                                 "passage": r["generator_passage"], "confidence": confidence,
                                 "fix": "none" if ok else "no_evidence", "fix_detail": ""} for r in rels]}
        if system == critic_mod._DEBATE:  # re-read the relation's passage with a tool, then rule
            rel = json.loads(user.split("Relation: ", 1)[1].split("\n", 1)[0])
            if "Observation:" not in user:
                return {"thought": "read it", "action": {"tool": "read_passages",
                                                         "args": {"passage": rel["passage"], "before": 0, "after": 0}}}
            ok = edge_supported() if callable(edge_supported) else edge_supported
            return {"thought": "ruled", "final": {"verdict": "accept" if ok else "reject", "quote": rel["quote"],
                                                  "passage": rel["passage"], "confidence": "high", "fix": "none"}}
        if system == critic_mod._CONTRADICTION:
            return {"contradiction": bool(contradiction), "detail": contradiction or ""}
        if system == critic_mod._PROMPT:
            return {"prompt": "Active prompt plus rule: copy numbers exactly.", "rules": ["copy numbers exactly"]}
        raise AssertionError(system)

    return FakeLlm(reply=reply)


class FakeJudge:
    def __init__(self, same=True):
        self._same, self.calls = same, []

    def matches(self, candidate, nodes):
        self.batches = getattr(self, "batches", 0) + 1  # one judge call per commit
        return [self.same(candidate, n) for n in nodes]

    def same(self, candidate, node):
        self.calls.append((candidate["name"], node.name))
        return self._same(candidate, node) if callable(self._same) else self._same


class FakeExtractor:
    """Agent 3 signals: words as keywords, `timeout`-like variables as invariants, the sentence as a fact."""

    def __init__(self, signals=None):
        self.signals, self.pinned = signals, []

    def extract(self, text, pinned=()):
        self.pinned.append(list(pinned))
        if self.signals is not None:
            return self.signals
        ws = words(text)
        return {"facts": [text], "keywords": [w for w in ws if len(w) > 3],
                "invariants": [w for w in ws if w in ("timeout", "latency", "retries")]}


class Pipeline:
    def __init__(self, db, generator=None, judge=None, extractor=None, scorer=None, llm=None):
        self.db = db
        self.embedder = FakeEmbedder()
        self.generator = generator or FakeGenerator()
        self.scorer = scorer or FakeScorer()
        self.llm = llm or fake_llm()
        self.critic = critic_mod.Critic(IntakeQueries(db), self.embedder, self.scorer, self.llm)
        self.judge = judge or FakeJudge()
        self.extractor = extractor or FakeExtractor()
        self.handlers = handlers(db, Agents(self.embedder, self.generator, self.critic, self.judge, self.extractor))

    def run(self):
        outbox.drain(self.db, self.handlers)

    def upload(self, content: bytes, name: str = "a.txt") -> str:
        return upload_document(SqlIntakeUnitOfWork(self.db), name, content).id

    def q(self, sql: str, **params):
        with self.db.connect() as conn:
            return conn.execute(text(sql), params).all()

    def one(self, sql: str, **params):
        with self.db.connect() as conn:
            return conn.execute(text(sql), params).scalar()

    def events(self) -> list[str]:
        return [r.name for r in self.q("select name from outbox order by id")]


class ScriptedChatModel:
    """A LangChain chat model for the Deep Agents harnesses: each turn is a list of (tool name, args) calls.
    The response tool is named after the result model (e.g. "Drafts"). Records the tool names it was offered."""

    def __new__(cls, *turns):
        from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
        from langchain_core.messages import AIMessage

        class _Model(GenericFakeChatModel):
            offered: list = []

            def bind_tools(self, tools, **kw):
                self.offered.append([getattr(t, "name", None) or t.get("name") for t in tools])
                return self

        messages = iter([AIMessage("", tool_calls=[{"name": n, "args": a, "id": f"t{i}.{j}"} for j, (n, a) in
                                                   enumerate(turn)]) for i, turn in enumerate(turns)])
        model = _Model(messages=messages)
        model.offered = []
        return model
