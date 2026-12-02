"""Agent 1 over an LLM. The system prompt is the batch's PromptVersion; critiques travel in the user message (§5.2)."""

import json

from kg.construction.infrastructure import react
from kg.semantic.ports import LlmGateway

_NODE = '{"name": str, "type": str, "facts": [str], "keywords": [str], "invariants": [str]}'
_GRANULARITY = (
    "One node per concept or entity. A rule, amount, threshold or property of a concept is a fact of that "
    "concept's node, never a node of its own (\"X is at least N% of Y\" belongs to X). "
    "A table (rows joined with \"; \") becomes one node whose facts are its header row and then its rows, one "
    "fact per row, copied exactly. Name a table node after what the table classifies or lists, taken from the "
    "sentence or heading that introduces it (\"<what it classifies> (<the passage's word for table>)\"), never "
    "after its column headers. "
    "If a concept is already in the existing nodes, link to it instead of drafting it again.\n"
    "Name every node with its own name and abbreviation as the passage writes them; never combine one concept's "
    "name with another's abbreviation. When the passages name a general concept and, separately, kinds of it "
    "(each named with the same head noun and its own qualifier, each with its own part, rules or procedure), the "
    "general concept and each kind are separate nodes, and you must add the edge general \"has-type\" kind for "
    "every kind; give each kind the facts about that kind only.\n"
    "Exception: a named level, grade, rank or category on a scale is a node of its own, so that a document that "
    "uses it and a document that defines it meet at one node. Name it with the level and the quantity or scale it "
    "belongs to, taken from the passage (\"<level> (<quantity>)\"); two quantities that share a level name are two "
    "nodes. Its facts are what the passage states about it: its range or criteria where the passage defines it, "
    "otherwise the sentence that uses it. Where a table lists it as a row, keep the table node as above and add "
    "the edge table \"has-level\" level, one per row the table gives; do not also add level \"defined-by\" table. "
    "Where a passage makes a level a condition of something "
    "(a table row or a rule saying that something needs a given level of a quantity), add the edge that thing "
    "\"requires\" level, one edge per required level; this applies also when that thing is itself a level. Before "
    "drafting such a level, look among the existing nodes for the same level of the same quantity, also under "
    "another name for the quantity, and link to it if it is there; otherwise draft it.\n"
    "Levels of a concept: when a passage divides a concept into named levels, grades, ranks or categories, each "
    "with its own criteria, amount or share, draft the concept and each level as separate nodes, and add the edge "
    "concept \"has-level\" level for each one. A level's facts are the statements about that level only (its "
    "criteria, amount, share); rules for the whole concept stay facts of the concept. Never fold the levels into "
    "the concept or into each other. When the passages name the set of levels (a table of them, or a phrase "
    "listing them), that set is one node, named as the passages name it; if it is a table, it is that table's "
    "node. Then add concept \"has-level\" set and set \"has-level\" level for each level, and do not also link "
    "the concept to each level directly.\n"
    "Conditions on a level: \"requires\" only for a level of a quantity that every way of reaching it needs. "
    "When the passages give alternatives (one combination or another), keep each combination as a fact of the "
    "level, and link the level \"accepts-level\" each level of a quantity that at least one of its combinations "
    "accepts. When one level's amount or share is computed from another's, that is a fact of the level, never "
    "\"requires\".\n"
    "Relation types: use the verb the passage uses for that link, with its agent, object and direction. A "
    "relation the passage only implies (one entity is mentioned near another, a heading covers a rule, a "
    "decision is cited as a legal basis) is not a relation; leave it out.\n"
    "Every edge gives its evidence: \"quote\", the words of one passage that state the link, copied exactly, and "
    "\"passage\", that passage's number in brackets. An edge without both is rejected."
)
_EDGE = '{"source": key or "node:<id>", "type": str, "target": key or "node:<id>", "quote": str, "passage": int}'
_DEBATE = (
    "You are Agent 1. The critic doubts one of your relations. Read the passages with the tools, then answer "
    '"final": {"decision": "revise" | "defend" | "withdraw", "type": str, "reverse": bool, "quote": str, '
    '"passage": int, "reason": str}.\n'
    "- revise: give the corrected type, or reverse: true when the passages state the other direction.\n"
    "- defend: keep the relation; quote a passage the critic has not read that states it.\n"
    "- withdraw: quote the passage that shows the link is absent or stated differently.\n"
    "The relation's \"context\" holds the passages around it and around the passage the critic cited, already "
    "read: call a tool only for text it does not hold.\n"
    "A defend or withdraw without a quote copied from a passage you read (the context or a tool) is not accepted."
)
_REVISE = (
    "Keep every fact the passages state: fix a fact by copying the passage's own words more closely; remove a "
    "fact only when no passage states it. A table row is copied whole, as one fact."
)


def _passages(passages: list[dict]) -> str:
    return "\n".join(f"[{p['position']}] {p['text']}" for p in passages)


class LlmGenerator:
    def __init__(self, llm: LlmGateway):
        self._llm = llm

    def generate(self, system_prompt, passages, existing):
        reply = self._llm.complete_json(system_prompt, (
            f"Passages:\n{_passages(passages)}\n\n"
            f"Existing nodes you may link to (refer to them as \"node:<id>\"):\n{json.dumps(existing, ensure_ascii=False)}\n\n"
            f"{_GRANULARITY}\n"
            f'Reply as {{"nodes": [{_NODE[:-1]}, "key": str}}], '
            f'"edges": [{_EDGE}]}}'
        ))
        return reply.get("nodes", []), reply.get("edges", [])

    def revise(self, system_prompt, candidate, critique, passages):
        reply = self._llm.complete_json(system_prompt, (
            f"Passages:\n{_passages(passages)}\n\nYour previous draft:\n{json.dumps(candidate)}\n\n"
            f"The critic rejected it ({critique['kind']}): {critique['detail']}\n"
            f"{_REVISE}\n"
            f'Fix the draft. Reply as {{"node": {_NODE}}}'
        ))
        return reply["node"]

    def revise_edge(self, system_prompt, edge, critique, passages):
        reply = self._llm.complete_json(system_prompt, (
            f"Passages:\n{_passages(passages)}\n\nYour relation {json.dumps(edge, ensure_ascii=False)} was "
            f"rejected: {critique}\nGive the relation type the passages support, or \"none\" if they state no "
            "relation; reverse: true if they state it in the other direction; the quote and passage number that "
            'state it. Reply as {"type": str, "reverse": bool, "quote": str, "passage": int}'
        ))
        return reply

    def debate_turn(self, relation, history, tools):
        return react.turn(self._llm, _DEBATE, (
            f"Relation: {json.dumps(relation, ensure_ascii=False)}\n"
            f"Review so far: {json.dumps(history, ensure_ascii=False)}"
        ), tools)

    def regenerate(self, system_prompt, name, passages):
        reply = self._llm.complete_json(system_prompt, (
            f"Passages:\n{_passages(passages)}\n\nExtract only the node \"{name}\". Reply as {{\"node\": {_NODE}}}"
        ))
        return reply["node"]
