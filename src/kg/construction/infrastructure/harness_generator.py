"""Agent 1 on the Deep Agents harness: it may search the graph and open existing nodes before it drafts.
`revise_edge` and `regenerate` stay one JSON call (regenerate must stay comparable for the regression check, A5)."""

import json

from pydantic import BaseModel, Field

from kg.construction.infrastructure.generator_llm import _GRANULARITY, LlmGenerator, _passages
from kg.harness.runner import Harness, node_tools, vector_search
from kg.shared import settings

_MORE = "Other existing nodes may not be listed above: search_nodes finds them, and you may link to them the same way."


class NodeOut(BaseModel):
    key: str = Field(description="local key, unique within this reply; edges refer to it")
    name: str
    type: str
    facts: list[str]
    keywords: list[str] = []
    invariants: list[str] = []


class EdgeOut(BaseModel):
    source: str = Field(description='a node key from this reply, or "node:<id>" of an existing node')
    type: str
    target: str = Field(description='a node key from this reply, or "node:<id>" of an existing node')
    quote: str = Field("", description="the words of one passage that state the link, copied exactly")
    passage: int | None = Field(None, description="that passage's number in brackets")


class Drafts(BaseModel):
    nodes: list[NodeOut]
    edges: list[EdgeOut] = []


class Revised(BaseModel):
    node: NodeOut


class HarnessGenerator(LlmGenerator):
    def __init__(self, llm, harness: Harness, graph, embedder):
        super().__init__(llm)
        self._harness = harness
        self._tools = node_tools(vector_search(graph.nearest_active_roots, embedder), graph.get_root)

    def generate(self, system_prompt, passages, existing):
        out = self._harness.run((
            f"Passages:\n{_passages(passages)}\n\n"
            f"Existing nodes you may link to (refer to them as \"node:<id>\"):\n{json.dumps(existing, ensure_ascii=False)}\n"
            f"{_MORE}\n\n{_GRANULARITY}"
        ), Drafts, self._tools, system=system_prompt)
        return [n.model_dump() for n in out.nodes], [e.model_dump() for e in out.edges]  # generate_drafts drops bad ends

    def revise(self, system_prompt, candidate, critique, passages):
        out = self._harness.run((
            f"Passages:\n{_passages(passages)}\n\nYour previous draft:\n{json.dumps(candidate, ensure_ascii=False)}\n\n"
            f"The critic rejected it ({critique['kind']}): {critique['detail']}\nFix the draft."
        ), Revised, self._tools, system=system_prompt)
        return out.node.model_dump(exclude={"key"})


def build(llm, graph, embedder) -> HarnessGenerator:
    from kg.harness.chat_models import chat_model

    model = chat_model(settings.GENERATOR_MODEL, effort=settings.GENERATOR_EFFORT, timeout=300)
    return HarnessGenerator(llm, Harness("generator", model, max_steps=10), graph, embedder)
