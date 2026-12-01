import json

from kg.semantic.ports import LlmGateway

_SYSTEM = (
    "You summarise one community of a knowledge graph built from regulation and academic documents: a group of "
    "nodes that are densely linked. Use only the facts given; add nothing of your own, no numbers or names that are "
    "not in them. Write in the language of the facts. Give: title, a short name for what the community is about "
    "(at most 10 words); summary, two to four sentences on what it covers and how its parts relate; findings, the "
    "3 to 8 most important rules, conditions, amounts or definitions in it, each one sentence that keeps the exact "
    "numbers, with the names of the nodes whose facts state it, exactly as given. "
    'Reply as {"title": str, "summary": str, "findings": [{"text": str, "nodes": [str]}]}.'
)


class LlmCommunitySummariser:
    def __init__(self, llm: LlmGateway):
        self._llm = llm

    def summarise(self, members: list[dict], relations: list[dict]) -> dict:
        user = "Nodes:\n" + "\n".join(json.dumps(m, ensure_ascii=False) for m in members)
        if relations:
            user += "\n\nRelations:\n" + "\n".join(f"{r['source']} --{r['type']}--> {r['target']}" for r in relations)
        return self._llm.complete_json(_SYSTEM, user)
