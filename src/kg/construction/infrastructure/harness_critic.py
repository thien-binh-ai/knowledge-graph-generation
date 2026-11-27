"""Agent 2 on the Deep Agents harness: span retrieval and BERTScore are inherited unchanged; only the LLM checks run
as an agent that may read around the span, or search the same document version, before it rules.
Prompt proposals stay one JSON call."""

import json

from pydantic import BaseModel

from kg.construction.infrastructure.critic import _CONTRADICTION, _EDGE, Critic
from kg.harness.runner import Harness, passage_tools, vector_search
from kg.shared import settings


class NodeVerdict(BaseModel):
    contradiction: bool
    detail: str = ""


class EdgeVerdict(BaseModel):
    supported: bool
    critique: str = ""


class HarnessCritic(Critic):
    def __init__(self, intake, embedder, scorer, llm, harness: Harness):
        super().__init__(intake, embedder, scorer, llm)
        self._harness = harness

    def _tools(self, document_id, version):
        search = vector_search(lambda v, k: self._intake.search_passages(document_id, version, v, k), self._embedder)
        return passage_tools(self._intake.passages(document_id, version), search)

    @staticmethod
    def _span_text(span) -> str:
        return (f"Passage (ids {list(span.passage_ids)}), an excerpt of a longer document; text before or after it "
                f"may qualify it or state the relation:\n{span.text}")

    def _contradiction(self, candidate, span, document_id, version):
        out = self._harness.run(f"Draft:\n{json.dumps(candidate, ensure_ascii=False)}\n\n{self._span_text(span)}",
                                NodeVerdict, self._tools(document_id, version), system=_CONTRADICTION)
        return (out.detail or "contradiction") if out.contradiction else None

    def _edge_check(self, source, type, target, span, document_id, version):
        out = self._harness.run((
            f"Source node: {json.dumps(source, ensure_ascii=False)}\nRelation: {type}\n"
            f"Target node: {json.dumps(target, ensure_ascii=False)}\n\n{self._span_text(span)}"
        ), EdgeVerdict, self._tools(document_id, version), system=_EDGE)
        return out.supported, out.critique or None


def build(intake, embedder, scorer, llm) -> HarnessCritic:
    from kg.harness.chat_models import chat_model

    return HarnessCritic(intake, embedder, scorer, llm, Harness("critic", chat_model(settings.CHECK_CLAUDE_MODEL)))
