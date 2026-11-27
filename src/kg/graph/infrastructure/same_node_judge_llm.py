import json

from kg.graph.domain.knowledge_node import KnowledgeNode
from kg.semantic.ports import LlmGateway

_SYSTEM = (
    "Decide, for each existing entry B1..Bn, whether it and the new entry A should be one knowledge-graph node. "
    "They should when they describe the same concept or entity, also when one entry only states a rule, amount, "
    "threshold or property of the other (e.g. \"Mức bố trí Quỹ X\" and \"Quỹ X\", or entries whose facts say the "
    "same thing). They should not when they are distinct things that are merely related (a council and the "
    "scholarship it awards, a regulation and the university that issued it). Ignore differences in the type "
    'label. Reply as {"same": [bool, ...]} with exactly one boolean per B, in order.'
)


class LlmSameNodeJudge:
    def __init__(self, llm: LlmGateway):
        self._llm = llm

    @staticmethod
    def _user(candidate: dict, nodes: list[KnowledgeNode]) -> str:
        entries = "\n\n".join(
            f"B{i + 1}:\n" + json.dumps({"name": n.name, "type": n.type, "aliases": n.aliases,
                                         "facts": [f["text"] for f in n.facts][:20]}, ensure_ascii=False)
            for i, n in enumerate(nodes)
        )
        return f"A:\n{json.dumps(candidate, ensure_ascii=False)}\n\n{entries}"

    def _verdicts(self, candidate: dict, nodes: list[KnowledgeNode]):
        return self._llm.complete_json(_SYSTEM, self._user(candidate, nodes)).get("same")

    def matches(self, candidate: dict, nodes: list[KnowledgeNode]) -> list[bool]:
        verdicts = self._verdicts(candidate, nodes)
        if not isinstance(verdicts, list) or len(verdicts) != len(nodes):
            raise ValueError(f"judge returned {verdicts!r} for {len(nodes)} entries")  # retried by the outbox
        return [bool(v) for v in verdicts]
