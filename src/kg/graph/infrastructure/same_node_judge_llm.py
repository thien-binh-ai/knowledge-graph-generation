import json

from kg.graph.domain.knowledge_node import KnowledgeNode
from kg.semantic.ports import LlmGateway

_SYSTEM = (
    "Decide, for each existing entry B1..Bn, whether it and the new entry A should be one knowledge-graph node. "
    "They should when they describe the same concept or entity, also when one entry is only a single rule, amount, "
    "threshold or property of the other and has no identity of its own (e.g. \"the limit of X\" and \"X\", "
    "or entries whose facts say the same thing), and when both are the same level, grade or category of the same "
    "quantity or scale, even if one only uses it as a condition and the other defines its range or criteria. "
    "Decide the quantity from what the facts say is classified, not from the label in brackets: a quantity "
    "aggregated over many items (an average or total over a period) is the same quantity under any of its names, "
    "and is a different quantity from the value of one single item, even when both use the same level names and "
    "ranges. When an entry's facts do not say what it classifies, take it from its name, and call it a "
    "single-item value only when a fact names that single item. "
    "A level that one document only uses (\"from level L of quantity Q\") is the same node as the level L that "
    "another document defines with its range, when a fact of either says Q is determined, rated or classified "
    "under that other document or its scale, or when both classify Q under its own name or a synonym. Decide every "
    "level of one scale the same way: if L1 of Q matches L1 of the defining scale, L2 of Q matches L2. "
    "They should not when they are distinct things that are merely related (a body and what it grants, a "
    "regulation and the organisation that issued it); when they share a level name but belong to "
    "different quantities or scales; when they are two different levels, grades, ranks, types or categories of "
    "one concept (its first and its third level are two nodes); when one is a named level, subtype or category of "
    "the other (a level is not its parent concept, even if it states the parent's rules); or when one is a table "
    "or a multi-step procedure of the other. Ignore differences in the type "
    'label. First give, for each B, one sentence naming what A and B each are (and, for levels, which quantity '
    'each classifies); then decide. Reply as {"why": [str, ...], "same": [bool, ...]} with exactly one entry '
    'per B in each list, in order.'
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

    last_reasons: list[str] = []  # the "why" of the latest call, one per entry; commit_node records it

    def _verdicts(self, candidate: dict, nodes: list[KnowledgeNode]):
        reply = self._llm.complete_json(_SYSTEM, self._user(candidate, nodes))
        why = reply.get("why")
        self.last_reasons = [str(w) for w in why] if isinstance(why, list) and len(why) == len(nodes) else []
        return reply.get("same")

    def matches(self, candidate: dict, nodes: list[KnowledgeNode]) -> list[bool]:
        verdicts = self._verdicts(candidate, nodes)
        if not isinstance(verdicts, list) or len(verdicts) != len(nodes):
            raise ValueError(f"judge returned {verdicts!r} for {len(nodes)} entries")  # retried by the outbox
        return [bool(v) for v in verdicts]
