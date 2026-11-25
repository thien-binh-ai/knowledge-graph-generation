"""Agent 1 and Agent 2 as the Construction context sees them. Candidates are dicts with
name, type, facts[str], keywords[str], invariants[str]; passages are dicts with id, position, text."""

from typing import Protocol

from kg.construction.domain.critique import Verification


class Generator(Protocol):  # Agent 1
    def generate(self, system_prompt: str, passages: list[dict], existing: list[dict]) -> tuple[list[dict], list[dict]]:
        """Node candidates (each with a local "key") and edges {"source", "type", "target"}, where an end is a
        node key or "node:<id>" for an existing root from `existing` [{id, name, type}]."""

    def revise(self, system_prompt: str, candidate: dict, critique: dict, passages: list[dict]) -> dict: ...

    def revise_edge(self, system_prompt: str, edge: dict, critique: str, passages: list[dict]) -> str:
        """The new relation type."""

    def regenerate(self, system_prompt: str, name: str, passages: list[dict]) -> dict:
        """Draft the node `name` again from its source passages (regression check, A5)."""


class Critic(Protocol):  # Agent 2
    def verify_node(self, candidate: dict, document_id: str, version: int) -> Verification: ...

    def verify_edge(self, source: dict, type: str, target: dict, document_id: str, version: int
                    ) -> tuple[dict | None, bool, str | None]:
        """(span {passage_ids, text} or None, supported, critique)."""

    def propose_prompt(self, current: str, critiques: list[dict]) -> tuple[str, list[str]]:
        """(new prompt text, rules added)."""

    def consolidate(self, text: str) -> str: ...
