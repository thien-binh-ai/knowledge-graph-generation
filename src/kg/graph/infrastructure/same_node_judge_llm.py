import json

from kg.graph.domain.knowledge_node import KnowledgeNode
from kg.semantic.ports import LlmGateway

_SYSTEM = (
    "Decide whether two knowledge-graph entries describe the same concept or entity (not merely related ones). "
    'Reply as {"same": bool, "reason": str}.'
)


class LlmSameNodeJudge:
    def __init__(self, llm: LlmGateway):
        self._llm = llm

    def same(self, candidate: dict, node: KnowledgeNode) -> bool:
        existing = {"name": node.name, "type": node.type, "aliases": node.aliases,
                    "facts": [f["text"] for f in node.facts][:20]}
        reply = self._llm.complete_json(_SYSTEM, f"A:\n{json.dumps(candidate)}\n\nB:\n{json.dumps(existing)}")
        return bool(reply.get("same"))
