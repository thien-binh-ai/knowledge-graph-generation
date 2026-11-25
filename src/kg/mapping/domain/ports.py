from typing import Protocol


class SignalExtractor(Protocol):
    def extract(self, text: str) -> dict:
        """{"facts": [str], "keywords": [str], "invariants": [str]}; invariants = variables and requirements."""
