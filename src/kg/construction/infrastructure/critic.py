"""Agent 2: retrieves its own span (A3), scores raw BERTScore P/R (A12), and runs the LLM contradiction veto (A2)."""

import json
import re

from kg.construction.domain.critique import Span, Verification
from kg.construction.domain.edge_checks import normalize
from kg.construction.infrastructure import react
from kg.harness.skills import skill_texts
from kg.semantic.ports import BertScorer, Embedder, LlmGateway, cosine
from kg.shared import settings

_CONTRADICTION = (
    "You are Agent 2, a strict fact checker. Compare a draft with its source passage. Report a contradiction only "
    "when a number, unit, comparison, negation or condition in the draft differs from the passage. "
    'Reply as {"contradiction": bool, "detail": str}.'
)
_EDGE = (
    "You are Agent 2, a strict fact checker. Decide whether the passage states the relation between the two "
    "nodes. Supported only when the passage names or clearly refers to both, and states this link between them "
    "with this meaning and direction: who does what to whom, what requires or accepts what, what is a level or "
    "row of what. Not supported when the link is only implied: the two are mentioned near each other, the "
    "passage gives the act to another actor, one is only cited as a legal basis, or the type says more than the "
    "passage (\"assigns\" where the passage says \"announces\", \"requires\" where it is one accepted option). "
    "A table flattened to text gives its header, then its rows one after another; a row label written once "
    "covers the rows after it until the next label (merged cells), so every value combination listed under a "
    "label belongs to that label. Use the nodes' facts to see how the rows split. "
    'Reply as {"supported": bool, "critique": str}.'
)
_VERDICT = (
    '{"verdict": "accept" | "reject", "quote": str, "passage": int, "confidence": "high" | "medium" | "low", '
    '"fix": "none" | "reverse_direction" | "change_type" | "change_endpoint" | "no_evidence", "fix_detail": str}'
)


WINDOW_CACHE_MAX = 50_000  # window vectors kept by one critic


def _vocabulary() -> str:
    return next((t.split("---", 2)[-1] for p, t in skill_texts().items() if p.endswith("/edge-vocabulary/SKILL.md")), "")


# Static, so it is cached (prompt caching): rules, vocabulary and the answer shape; the relations come after it.
_EDGES = (
    f"{_EDGE}\n\nRelation types the generator chooses from:\n{_vocabulary()}\n\n"
    "Check every relation below against the numbered passages. For each, quote the words of one passage that "
    "state it, copied exactly, with that passage's number; on reject, quote the passage closest to it and say "
    "what would fix it: reverse_direction, change_type (fix_detail: the type the passage supports), "
    "change_endpoint (fix_detail: the node the passage names), or no_evidence. confidence: high when the quote "
    "states the link in so many words, medium when it needs the table layout or a nearby sentence, low otherwise.\n"
    f'Reply as {{"results": [{{"id": str, {_VERDICT[1:]}]}}'
)
_DEBATE = (
    f"{_EDGE}\n\nRelation types:\n{_vocabulary()}\n\n"
    "You review one relation the generator defends, revises or withdraws. Read the passages with the tools. "
    "The relation's \"context\" holds the passages around it and around the passage the critic cited, already "
    "read: call a tool only for text it does not hold. "
    "Change a reject into accept only on a quote you had not read before, or when the relation was revised and "
    f"a passage states the revised relation. Answer \"final\": {_VERDICT}"
)


def _norm(text: str) -> str:
    """Case, whitespace and the separators PDF tables are flattened with do not change what a fact says."""
    return " ".join(text.lower().replace(";", " ").replace("|", " ").split())
_OPERATOR = re.compile(r"[<>=≤≥%]")


def _tokens(text: str) -> set[str]:
    return set(re.findall(r"[^\W\d_]{2,}|\d+(?:[.,]\d+)?", normalize(text)))


def _restates(invariant: str, facts: list[str]) -> bool:
    """The invariant only repeats words of one verbatim fact, with no comparison or share of its own: a copied
    fact cannot contradict its passage, so neither can such an invariant. One with an operator (<=, %, =) is
    the model's own reading of a rule, where the veto did catch differences."""
    words = _tokens(invariant)
    return bool(words) and not _OPERATOR.search(invariant) and any(words <= _tokens(f) for f in facts)


_PROMPT = (
    "You maintain the system prompt of an extraction agent. Turn the critiques of its rejected drafts into short, "
    "general rules and merge them into the prompt. Keep it concise. "
    'Reply as {"prompt": str, "rules": [str]}.'
)


class Critic:
    def __init__(self, intake, embedder: Embedder, scorer: BertScorer, llm: LlmGateway, edge_llm: LlmGateway = None):
        self._intake, self._embedder, self._scorer, self._llm = intake, embedder, scorer, llm
        self._edge_llm = edge_llm or llm  # relation checks (KG_CRITIC_CLAUDE_MODEL)
        self._window_vectors: dict[str, list[float]] = {}  # window text → vector (_embed_windows)

    def _span(self, claim: str, document_id: str, version: int, locate: str | None = None,
              scope: set[str] | None = None) -> Span | None:
        """Best window of 1–3 consecutive sentences around the nearest passages (A3).

        Several hits, not just the nearest: a document can repeat near-identical text (two tables with the
        same header and rows), and the nearest one by embedding is not always the one the draft came from.
        Windows are ranked by embedding cosine, one embedder call for all of them: BERTScore (seconds per
        pair on a laptop) then runs once, on the chosen window only.
        """
        query = self._embedder.embed([claim])[0]
        # `locate`, if given, only finds the passages to centre windows on; windows are still ranked by `claim`
        hits = self._intake.search_passages(
            document_id, version, self._embedder.embed([locate])[0] if locate else query, 3)
        hits = [h for h in hits if h["cosine"] >= settings.SPAN_MIN_COSINE]
        if not hits:
            return None
        by_pos = {p["position"]: p for p in self._intake.passages(document_id, version)}
        n = settings.SPAN_MAX_SENTENCES
        windows: dict[tuple[int, int], Span] = {}
        for centre in (h["position"] for h in hits):
            for start in range(centre - n + 1, centre + 1):
                for size in range(1, n + 1):
                    window = [by_pos.get(i) for i in range(start, start + size)]
                    if centre < start + size and None not in window:
                        windows[(start, size)] = Span(tuple(p["id"] for p in window), " ".join(p["text"] for p in window))
        spans = list(windows.values())
        # A window that contains the claim word for word wins: near-identical sentences that differ in one
        # word (one item's abbreviation for another's) embed almost the same, and picking the wrong one
        # made the veto report a contradiction the draft does not have. Shortest such window first.
        verbatim = [s for s in spans if _norm(claim) in _norm(s.text)]
        # The same text can stand in several passages (two tables with identical rows): the one inside the
        # passages the draft was generated from is its source, and the window must hold it, not a twin elsewhere.
        own = [s for s in verbatim if scope and set(s.passage_ids) <= scope]
        verbatim = own or verbatim
        if verbatim:
            return min(verbatim, key=lambda s: len(s.text))
        vectors = self._embed_windows([s.text for s in spans])
        return max(zip(spans, vectors), key=lambda sv: cosine(query, sv[1]))[0]

    def _embed_windows(self, texts: list[str]) -> list[list[float]]:
        """Window vectors by text. Nearby facts share windows, so a node check re-embedded ~3/4 of its windows;
        the same text always gives the same vector, so caching changes no result."""
        missing = [t for t in dict.fromkeys(texts) if t not in self._window_vectors]
        if missing:
            if len(self._window_vectors) + len(missing) > WINDOW_CACHE_MAX:
                self._window_vectors.clear()  # shortcut: drop all when full, an LRU if documents outgrow it
            self._window_vectors.update(zip(missing, self._embedder.embed(missing)))
        found = dict(self._window_vectors)  # a copy: another worker thread may clear the cache meanwhile
        return [found[t] if t in found else self._embedder.embed([t])[0] for t in texts]

    def verify_node(self, candidate, document_id, version, scope: list[str] | None = None):
        """Each fact is checked against its own best window: a node's facts often come from passages far apart
        (a table row, a rate, a share), and no single 1–3 sentence window holds them all, so one window for all
        facts rejected complete drafts and rewarded dropping facts. P is the weakest fact's, so any fact the
        passages do not state still fails the draft. R compares the paraphrased facts with their windows."""
        facts = [str(f) for f in candidate.get("facts", []) if str(f).strip()]
        if not facts:
            return Verification(None)
        spans = []
        name = str(candidate.get("name", ""))
        for fact in facts:
            # a short fact (a table row) alone matches unrelated lines; the node's name locates its passage
            span = self._span(fact, document_id, version, locate=f"{name}: {fact}" if name else None,
                              scope=set(scope or ()))
            if span is None:
                return Verification(None)  # a fact with no passage at all
            spans.append(span)
        # A fact copied word for word from its window is fully supported. BERTScore's contextual embeddings score
        # such a copy well below 1 when it is a short piece cut from a longer text (a table row: P≈0.78), and it is
        # the slowest step, so it runs only for facts that are not verbatim.
        verbatim = [_norm(fact) in _norm(span.text) for fact, span in zip(facts, spans)]
        precisions = [1.0 if v else self._scorer.score(fact, span.text)[0]
                      for fact, span, v in zip(facts, spans, verbatim)]
        windows = list(dict.fromkeys(spans))  # same window for several facts → once, in first-use order
        span = Span(tuple(dict.fromkeys(i for s in windows for i in s.passage_ids)), " ".join(s.text for s in windows))
        # Recall is scored on the facts that are not verbatim. A verbatim fact is often one part of a longer
        # passage on purpose (one level's rows of a table that lists every level), so recall against the whole
        # passage would fail it; a qualifier it cut off is what the contradiction veto checks.
        loose = [(f, s) for f, s, v in zip(facts, spans, verbatim) if not v]
        r = 1.0
        if loose:
            loose_windows = list(dict.fromkeys(s for _, s in loose))
            _, r = self._scorer.score(" ".join(f for f, _ in loose), " ".join(s.text for s in loose_windows))
        # The veto looks for a number, unit, comparison, negation or condition that differs from the passage.
        # Facts copied word for word cannot differ, so it runs only when a fact is paraphrased or the draft adds
        # invariants of its own (the model's restatement of a rule, where it did catch differences).
        needs_veto = not all(verbatim) or any(not _restates(str(i), facts) for i in candidate.get("invariants") or []
                                              if str(i).strip())
        veto = self._contradiction(candidate, span, document_id, version) if needs_veto else None
        return Verification(span, min(precisions), r, veto)

    def _contradiction(self, candidate: dict, span: Span, document_id: str, version: int) -> str | None:
        """The LLM veto (A2): the contradiction detail, or None."""
        reply = self._llm.complete_json(_CONTRADICTION, f"Draft:\n{json.dumps(candidate)}\n\nPassage:\n{span.text}")
        return reply.get("detail") if reply.get("contradiction") else None

    def check_edges(self, relations, evidence):
        """Round 1 for relations of one passage block, in one call (phase 3)."""
        listed = [{"id": r["id"], "source": r["source"], "type": r["type"], "target": r["target"],
                   "generator_quote": r.get("quote", ""), "generator_passage": r.get("passage")} for r in relations]
        reply = self._edge_llm.complete_json(_EDGES, (
            "Passages:\n" + "\n".join(f"[{p['position']}] {p['text']}" for p in evidence) +
            f"\n\nRelations:\n{json.dumps(listed, ensure_ascii=False)}"
        ))
        return {str(r.get("id")): r for r in reply.get("results", []) if isinstance(r, dict)}

    def debate_turn(self, relation, history, tools):
        return react.turn(self._edge_llm, _DEBATE, (
            f"Relation: {json.dumps(relation, ensure_ascii=False)}\n"
            f"Review so far: {json.dumps(history, ensure_ascii=False)}"
        ), tools)

    def evidence(self, source: dict, target: dict, passages: list[dict]) -> list[dict]:
        """The passages of the round-1 call: the shared window of both ends inside `passages` (the provenance
        pages), with the passages around it; all of `passages` when no window holds both."""
        span = self._shared_window(source, target, passages=passages)
        if span is None:
            return passages
        at = [p["position"] for p in passages if p["id"] in span.passage_ids]
        return [p for p in passages if min(at) - 2 <= p["position"] <= max(at) + 2]

    def _shared_window(self, source: dict, target: dict, document_id: str = "", version: int = 0,
                       passages: list[dict] | None = None) -> Span | None:
        """The shortest window of 1–3 consecutive passages that holds, word for word, a fact of each end.
        A node's facts come from several passages (a level has its table row, its amount and its share), and the
        nearest window by embedding is often one that speaks of only one end; the window both ends were drafted
        from is the one that can state the link between them."""
        def texts(n: dict) -> list[str]:
            return [_norm(str(f.get("text", f) if isinstance(f, dict) else f)) for f in n.get("facts", [])]

        def core(n: dict) -> str:
            """The name without its parenthesised qualifiers: how a passage refers to the node."""
            name = _norm(re.sub(r"\([^)]*\)", " ", str(n.get("name", ""))))
            return name if len(name) >= 3 else ""

        src, tgt = [t for t in texts(source) if t], [t for t in texts(target) if t]
        src_name, tgt_name = core(source), core(target)
        if not (src or tgt):
            return None

        def holds(joined: str) -> bool:
            """A fact of one end, and the other end by a fact or by its name."""
            has_src_fact, has_tgt_fact = any(f in joined for f in src), any(f in joined for f in tgt)
            has_src = has_src_fact or bool(src_name and src_name in joined)
            has_tgt = has_tgt_fact or bool(tgt_name and tgt_name in joined)
            return (has_src_fact or has_tgt_fact) and has_src and has_tgt
        ordered = sorted(passages if passages is not None else self._intake.passages(document_id, version),
                         key=lambda p: p["position"])
        best = None
        n = settings.SPAN_MAX_SENTENCES
        for i in range(len(ordered)):
            for size in range(1, n + 1):
                window = ordered[i:i + size]
                if len(window) < size or window[-1]["position"] - window[0]["position"] != size - 1:
                    break
                joined = _norm(" ".join(p["text"] for p in window))
                if holds(joined):
                    span = Span(tuple(p["id"] for p in window), " ".join(p["text"] for p in window))
                    if best is None or len(span.text) < len(best.text):
                        best = span
                    break
        return best

    def propose_prompt(self, current, critiques):
        reply = self._llm.complete_json(_PROMPT, f"Current prompt:\n{current}\n\nCritiques:\n{json.dumps(critiques)}")
        return reply["prompt"], reply.get("rules", [])

    def consolidate(self, text):
        reply = self._llm.complete_json(_PROMPT, f"This prompt is too long. Consolidate its rules:\n{text}\n\nCritiques:\n[]")
        return reply["prompt"]
