from kg.semantic.ports import LlmGateway

_SYSTEM = (
    "Extract matching signals from a natural-language input. "
    "Preserve the exact original language of the input (e.g. Vietnamese stays Vietnamese, do not translate). "
    "facts: the statements it makes; keywords: the terms that identify what it is about; "
    "invariants: the variables it references (e.g. timeout) and the requirements it states (e.g. timeout < 5 s). "
    'Reply as {"facts": [str], "keywords": [str], "invariants": [str]}.'
)


class LlmSignalExtractor:
    def __init__(self, llm: LlmGateway):
        self._llm = llm

    def extract(self, text: str, pinned: list[str] | tuple = ()) -> dict:
        reply = self._llm.complete_json(_SYSTEM, text)  # skills need the harness; one JSON call ignores `pinned`
        return {k: [str(x) for x in reply.get(k, [])] for k in ("facts", "keywords", "invariants")}
