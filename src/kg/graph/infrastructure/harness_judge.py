"""The merge judge (A4) on the Deep Agents harness: it may open any candidate in full before deciding.
Runs inside the graph lock (commit_node), hence the low step cap."""

from pydantic import BaseModel

from kg.graph.domain.knowledge_node import KnowledgeNode
from kg.graph.infrastructure.same_node_judge_llm import _SYSTEM, LlmSameNodeJudge
from kg.harness.runner import Harness, node_tools
from kg.shared import settings


class Matches(BaseModel):
    same: list[bool]


def _full(n: KnowledgeNode) -> dict:
    return {"id": n.id, "name": n.name, "type": n.type, "aliases": n.aliases, "facts": [f["text"] for f in n.facts]}


class HarnessSameNodeJudge(LlmSameNodeJudge):
    def __init__(self, llm, harness: Harness):
        super().__init__(llm)
        self._harness = harness

    def matches(self, candidate, nodes: list[KnowledgeNode], terms=None) -> list[bool]:
        """One harness run for all candidates: the agent opens the nodes it needs itself, so it is not swayed the
        way a single prompt listing them all is (see LlmSameNodeJudge.matches)."""
        verdicts, _ = self._verdicts(candidate, nodes, terms)
        if not isinstance(verdicts, list) or len(verdicts) != len(nodes):
            raise ValueError(f"judge returned {verdicts!r} for {len(nodes)} entries")  # retried by the outbox
        return [bool(v) for v in verdicts]

    def _verdicts(self, candidate, nodes: list[KnowledgeNode], terms=None):
        by_ref = {**{f"B{i + 1}": _full(n) for i, n in enumerate(nodes)}, **{n.id: _full(n) for n in nodes}}
        return self._harness.run(self._user(candidate, nodes, terms), Matches,
                                 node_tools(get=lambda ref: by_ref.get(ref.upper() if ref[:1] in "bB" else ref))).same, []


def build(llm) -> HarnessSameNodeJudge:
    from kg.harness.chat_models import chat_model

    return HarnessSameNodeJudge(llm, Harness("judge", chat_model(settings.CHECK_CLAUDE_MODEL), _SYSTEM, max_steps=4))
