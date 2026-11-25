"""Agent 2: retrieves its own span (A3), scores raw BERTScore P/R (A12), and runs the LLM contradiction veto (A2)."""

import json

from kg.construction.domain.critique import Span, Verification
from kg.semantic.ports import BertScorer, Embedder, LlmGateway
from kg.shared import settings

_CONTRADICTION = (
    "You are Agent 2, a strict fact checker. Compare a draft with its source passage. Report a contradiction only "
    "when a number, unit, comparison, negation or condition in the draft differs from the passage. "
    'Reply as {"contradiction": bool, "detail": str}.'
)
_EDGE = (
    "You are Agent 2, a strict fact checker. Decide whether the passage states the relation between the two "
    'nodes. Reply as {"supported": bool, "critique": str}.'
)
_PROMPT = (
    "You maintain the system prompt of an extraction agent. Turn the critiques of its rejected drafts into short, "
    "general rules and merge them into the prompt. Keep it concise. "
    'Reply as {"prompt": str, "rules": [str]}.'
)


class Critic:
    def __init__(self, intake, embedder: Embedder, scorer: BertScorer, llm: LlmGateway):
        self._intake, self._embedder, self._scorer, self._llm = intake, embedder, scorer, llm

    def _span(self, claim: str, document_id: str, version: int) -> Span | None:
        """Best window of 1–3 consecutive sentences around the nearest passage, by BERTScore F1 (A3)."""
        hits = self._intake.search_passages(document_id, version, self._embedder.embed([claim])[0], 1)
        if not hits or hits[0]["cosine"] < settings.SPAN_MIN_COSINE:
            return None
        by_pos = {p["position"]: p for p in self._intake.passages(document_id, version)}
        centre, best, best_f1 = hits[0]["position"], None, -1.0
        n = settings.SPAN_MAX_SENTENCES
        for start in range(centre - n + 1, centre + 1):
            for size in range(1, n + 1):
                window = [by_pos.get(i) for i in range(start, start + size)]
                if centre >= start + size or None in window:
                    continue
                span = Span(tuple(p["id"] for p in window), " ".join(p["text"] for p in window))
                p, r = self._scorer.score(claim, span.text)
                f1 = 2 * p * r / (p + r) if p + r else 0.0
                if f1 > best_f1:
                    best, best_f1 = span, f1
        return best

    def verify_node(self, candidate, document_id, version):
        claim = " ".join(candidate.get("facts", []))
        span = self._span(claim, document_id, version) if claim else None
        if span is None:
            return Verification(None)
        p, r = self._scorer.score(claim, span.text)
        reply = self._llm.complete_json(_CONTRADICTION, f"Draft:\n{json.dumps(candidate)}\n\nPassage:\n{span.text}")
        return Verification(span, p, r, reply.get("detail") if reply.get("contradiction") else None)

    def verify_edge(self, source, type, target, document_id, version):
        claim = f"{source['name']} {type} {target['name']}"
        span = self._span(claim, document_id, version)
        if span is None:
            return None, False, "no passage mentions this relation"
        reply = self._llm.complete_json(_EDGE, (
            f"Source node: {json.dumps(source)}\nRelation: {type}\nTarget node: {json.dumps(target)}\n\n"
            f"Passage:\n{span.text}"
        ))
        return {"passage_ids": list(span.passage_ids), "text": span.text}, bool(reply.get("supported")), reply.get("critique")

    def propose_prompt(self, current, critiques):
        reply = self._llm.complete_json(_PROMPT, f"Current prompt:\n{current}\n\nCritiques:\n{json.dumps(critiques)}")
        return reply["prompt"], reply.get("rules", [])

    def consolidate(self, text):
        reply = self._llm.complete_json(_PROMPT, f"This prompt is too long. Consolidate its rules:\n{text}\n\nCritiques:\n[]")
        return reply["prompt"]
