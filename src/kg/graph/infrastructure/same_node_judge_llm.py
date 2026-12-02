import json
from concurrent.futures import ThreadPoolExecutor

from kg.graph.domain.knowledge_node import KnowledgeNode
from kg.graph.infrastructure.sql_repositories import core_name, same_name
from kg.semantic.ports import LlmGateway
from kg.shared import settings
from kg.shared.table_context import TABLES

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
    "or a multi-step procedure of the other. When the input lists the document's own abbreviations, read every "
    "abbreviation as the document defines it: an abbreviation that only names a body, office or document in a "
    "fact (who issues, advises or decides) does not make the entry a different thing from one that names the "
    "concept itself. A fact that is a table row is read with the sentence that introduces its table, given as "
    "\"its table rows are introduced by\": two rows with the same level and range are the same node only when "
    "those sentences say the tables classify the same quantity. Ignore differences in the type "
    'label. First give, for each B, one sentence naming what A and B each are (and, for levels, which quantity '
    'each classifies); then decide. Reply as {"why": [str, ...], "same": [bool, ...]} with exactly one entry '
    'per B in each list, in order.'
)


def _full(name) -> str:
    """The whole name, qualifier included; only case and spacing ignored."""
    return " ".join(str(name or "").lower().split())


class LlmSameNodeJudge:
    def __init__(self, llm: LlmGateway):
        self._llm = llm

    @staticmethod
    def _user(candidate: dict, nodes: list[KnowledgeNode], terms: dict[str, str] | None = None) -> str:
        """terms: {abbreviation: expansion} and, under the key TABLES, {node id or "A": [table lead-ins]}."""
        tables = (terms or {}).get(TABLES) or {}
        terms = {k: v for k, v in (terms or {}).items() if k != TABLES}

        def entry(n: KnowledgeNode) -> dict:
            out = {"name": n.name, "type": n.type, "aliases": n.aliases}
            if tables.get(n.id):
                out["its table rows are introduced by"] = tables[n.id]
            out["facts"] = [f["text"] for f in n.facts][:20]
            return out
        entries = "\n\n".join(f"B{i + 1}:\n" + json.dumps(entry(n), ensure_ascii=False) for i, n in enumerate(nodes))
        if tables.get("A"):
            candidate = {**candidate, "its table rows are introduced by": tables["A"]}
        glossary = ("Abbreviations as the source document defines them:\n" + "\n".join(
            f"- {k}: {v}" for k, v in sorted(terms.items())) + "\n\n") if terms else ""
        return f"{glossary}A:\n{json.dumps(candidate, ensure_ascii=False)}\n\n{entries}"

    def _verdicts(self, candidate: dict, nodes: list[KnowledgeNode], terms: dict[str, str] | None = None):
        """(same list, reasons list) of one call; reasons are [] when the reply gives none per entry."""
        reply = self._llm.complete_json(_SYSTEM, self._user(candidate, nodes, terms))
        why = reply.get("why")
        return reply.get("same"), [str(w) for w in why] if isinstance(why, list) and len(why) == len(nodes) else []

    def matches(self, candidate: dict, nodes: list[KnowledgeNode], terms: dict[str, str] | None = None) -> list[bool]:
        return self.decide(candidate, nodes, terms)[0]

    def decide(self, candidate: dict, nodes: list[KnowledgeNode], terms: dict[str, str] | None = None
               ) -> tuple[list[bool], list[str]]:
        """A node with the same name as the candidate is judged alone, one call each, in parallel: judged among
        others, ten levels of one scale swayed the model into refusing the one node that matched, which it
        accepted every time it saw that node alone. The other nodes are judged together in one call: they
        merged in under a quarter of cases, and one call per node cost ten calls per commit."""
        verdicts, reasons = [False] * len(nodes), [""] * len(nodes)
        # The very same name, qualifier included, is the same node with no call: in four reference builds the
        # judge merged every such pair (the type label differing or not), 254 of 254. The draft then has its
        # node, so the other near nodes are not judged together either: that call merged one more node in 5 of
        # 254 such commits, a duplicate the next commit near it can still merge.
        exact = [i for i, n in enumerate(nodes) if settings.JUDGE_EXACT_NAME and _full(n.name) == _full(candidate.get("name"))]
        for i in exact:
            verdicts[i], reasons[i] = True, "the same name"
        alone = [i for i, n in enumerate(nodes)
                 if i not in exact and same_name(core_name(n.name), core_name(candidate.get("name", "")))]
        rest = [] if exact else [i for i in range(len(nodes)) if i not in alone]
        jobs = [[i] for i in alone] + ([rest] if rest else [])
        with ThreadPoolExecutor(max_workers=max(1, min(len(jobs), settings.JUDGE_PARALLEL))) as pool:
            results = list(pool.map(lambda job: self._group(candidate, [nodes[i] for i in job], terms), jobs))
        for job, (oks, whys) in zip(jobs, results):
            for i, ok, why in zip(job, oks, whys):
                verdicts[i], reasons[i] = ok, why
        return verdicts, reasons

    def _group(self, candidate: dict, nodes: list[KnowledgeNode], terms) -> tuple[list[bool], list[str]]:
        verdicts, reasons = self._verdicts(candidate, nodes, terms)
        if not isinstance(verdicts, list) or len(verdicts) != len(nodes):
            raise ValueError(f"judge returned {verdicts!r} for {len(nodes)} entries")  # retried by the outbox
        return [bool(v) for v in verdicts], reasons or [""] * len(nodes)
