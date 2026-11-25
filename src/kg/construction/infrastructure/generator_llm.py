"""Agent 1 over an LLM. The system prompt is the batch's PromptVersion; critiques travel in the user message (§5.2)."""

import json

from kg.semantic.ports import LlmGateway

_NODE = '{"name": str, "type": str, "facts": [str], "keywords": [str], "invariants": [str]}'


def _passages(passages: list[dict]) -> str:
    return "\n".join(f"[{p['position']}] {p['text']}" for p in passages)


class LlmGenerator:
    def __init__(self, llm: LlmGateway):
        self._llm = llm

    def generate(self, system_prompt, passages, existing):
        reply = self._llm.complete_json(system_prompt, (
            f"Passages:\n{_passages(passages)}\n\n"
            f"Existing nodes you may link to (refer to them as \"node:<id>\"):\n{json.dumps(existing)}\n\n"
            f'Reply as {{"nodes": [{_NODE[:-1]}, "key": str}}], '
            '"edges": [{"source": key or "node:<id>", "type": str, "target": key or "node:<id>"}]}'
        ))
        return reply.get("nodes", []), reply.get("edges", [])

    def revise(self, system_prompt, candidate, critique, passages):
        reply = self._llm.complete_json(system_prompt, (
            f"Passages:\n{_passages(passages)}\n\nYour previous draft:\n{json.dumps(candidate)}\n\n"
            f"The critic rejected it ({critique['kind']}): {critique['detail']}\n"
            f'Fix the draft. Reply as {{"node": {_NODE}}}'
        ))
        return reply["node"]

    def revise_edge(self, system_prompt, edge, critique, passages):
        reply = self._llm.complete_json(system_prompt, (
            f"Passages:\n{_passages(passages)}\n\nYour relation {json.dumps(edge)} was rejected: {critique}\n"
            'Give the relation type the passages support. Reply as {"type": str}'
        ))
        return reply["type"]

    def regenerate(self, system_prompt, name, passages):
        reply = self._llm.complete_json(system_prompt, (
            f"Passages:\n{_passages(passages)}\n\nExtract only the node \"{name}\". Reply as {{\"node\": {_NODE}}}"
        ))
        return reply["node"]
