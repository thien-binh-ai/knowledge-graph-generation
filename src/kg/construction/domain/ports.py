"""Agent 1 and Agent 2 as the Construction context sees them. Candidates are dicts with
name, type, facts[str], keywords[str], invariants[str]; passages are dicts with id, position, text."""

from typing import Protocol

from kg.construction.domain.critique import Verification


class Generator(Protocol):  # Agent 1
    def generate(self, system_prompt: str, passages: list[dict], existing: list[dict]) -> tuple[list[dict], list[dict]]:
        """Node candidates (each with a local "key") and edges {"source", "type", "target"}, where an end is a
        node key or "node:<id>" for an existing root from `existing` [{id, name, type}]."""

    def revise(self, system_prompt: str, candidate: dict, critique: dict, passages: list[dict]) -> dict: ...

    def revise_edge(self, system_prompt: str, edge: dict, critique: str, passages: list[dict]) -> dict:
        """{"type", "reverse": bool, "quote", "passage": position}; type "none" withdraws the relation."""

    def debate_turn(self, relation: dict, history: list[dict], tools) -> tuple[dict | None, list[dict]]:
        """One review turn (phase 5): ({"decision": revise|defend|withdraw, "type", "reverse", "quote", "passage",
        "reason"} or None when the turn ended without one, Thought/Action/Observation steps)."""

    def regenerate(self, system_prompt: str, name: str, passages: list[dict]) -> dict:
        """Draft the node `name` again from its source passages (regression check, A5)."""


class Critic(Protocol):  # Agent 2
    def verify_node(self, candidate: dict, document_id: str, version: int, scope: list[str] | None = None
                    ) -> Verification:
        """scope: the passages the draft was generated from; text repeated elsewhere is matched there first."""

    def evidence(self, source: dict, target: dict, passages: list[dict]) -> list[dict]:
        """The passages of `passages` the round-1 call shows for this relation."""

    def check_edges(self, relations: list[dict], evidence: list[dict]) -> dict[str, dict]:
        """Round 1 (phase 3), one call for relations of one passage block: {relation id: {"verdict": accept|reject,
        "quote", "passage": position, "confidence": high|medium|low, "fix", "fix_detail"}}."""

    def debate_turn(self, relation: dict, history: list[dict], tools) -> tuple[dict | None, list[dict]]:
        """One review turn: (a verdict as in check_edges, or None, steps)."""

    def propose_prompt(self, current: str, critiques: list[dict]) -> tuple[str, list[str]]:
        """(new prompt text, rules added)."""

    def consolidate(self, text: str) -> str: ...
