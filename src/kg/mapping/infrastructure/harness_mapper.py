"""Agent 3's signal extractor on the Deep Agents harness: it may search the graph so keywords use the graph's own
names. A user's /skill-name pins that skill for the run."""

from pydantic import BaseModel

from kg.mapping.infrastructure.signal_extractor_llm import _SYSTEM, LlmSignalExtractor
from kg.harness.runner import Harness, node_tools, vector_search
from kg.shared import settings


class Signals(BaseModel):
    facts: list[str] = []
    keywords: list[str] = []
    invariants: list[str] = []


class HarnessSignalExtractor(LlmSignalExtractor):
    def __init__(self, llm, harness: Harness, graph, embedder):
        super().__init__(llm)
        self._harness = harness
        self._tools = node_tools(vector_search(graph.nearest_active_roots, embedder))

    def extract(self, text: str, pinned=()) -> dict:
        out = self._harness.run(f"Input:\n{text}\n\nThe graph may name these concepts differently from the input.",
                                Signals, self._tools, pinned=pinned)
        return {k: [str(x) for x in v] for k, v in out.model_dump().items()}


def build(llm, graph, embedder) -> HarnessSignalExtractor:
    from kg.harness.chat_models import chat_model

    model = chat_model(settings.EXTRACTOR_CLAUDE_MODEL, max_tokens=2000, timeout=30)
    return HarnessSignalExtractor(llm, Harness("mapper", model, _SYSTEM, max_steps=3), graph, embedder)
