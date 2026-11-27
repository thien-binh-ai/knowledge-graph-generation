from typing import Protocol


class SignalExtractor(Protocol):
    def extract(self, text: str, pinned: list[str] | tuple = ()) -> dict:
        """{"facts": [str], "keywords": [str], "invariants": [str]}; invariants = variables and requirements.
        `pinned`: skill names the user invoked with a leading /name."""
