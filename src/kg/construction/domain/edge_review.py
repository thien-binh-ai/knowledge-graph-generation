"""Phase 5: a bounded debate between Agent 1 and Agent 2 about one relation still in doubt.

The tools read only the provenance window (pages page_min..page_max, see `window`) of the same document;
`widen_search` reads the whole document, once per review, and only after a search inside the window found nothing.
Each tool result is cached for the whole review; a call repeated with the same arguments in one turn ends the turn. A turn makes at most
`max_calls` calls.

Rules:
- Agent 1 answers revise | defend | withdraw. After a critic reject, defend needs a quote the critic has not read;
  after an accept the quote check doubted, it needs a quote from a passage read in this review. withdraw needs a
  quote showing the link is absent or stated differently. A revise that changes nothing is a defend.
- The critic turns reject into accept only on a quote it has not read before.
- accept → commit; withdraw with a quote → drop; defend without a new quote, or all rounds used → needs_review.
"""

import re

from kg.construction.domain.edge_checks import contains, normalize


class ReviewTools:
    """The tools of one review. passages: the document's passages [{id, position, text}] in reading order;
    window: (first, last) passage position allowed; search(query, k) → passages ranked over the whole document;
    graph: get_node(id) and neighbors(id)."""

    def __init__(self, passages: list[dict], window: tuple[int, int], page_size: int, search, graph, max_calls: int):
        self._all, self._window, self._page, self._search, self._graph = passages, window, page_size, search, graph
        self._max, self._cache, self._calls, self._turn = max_calls, {}, 0, set()
        self.read: dict[int, str] = {}  # passage position → text, everything any turn of this review has seen
        self.widened, self.window_empty, self.log = False, False, []
        self.turn_over = False

    def preload(self, positions: list, around: int) -> list[dict]:
        """The passages within `around` of each position, inside the window, read before the first turn and
        counted as read. Almost every turn began by reading its relation's passage and neighbours: one LLM call
        per turn spent fetching text that can be handed over."""
        wanted = {q for p in positions if isinstance(p, int) for q in range(p - around, p + around + 1)}
        return self._seen([p for p in self._all if p["position"] in wanted and self._in(p)])

    def start_turn(self) -> None:
        self._calls, self._turn, self.turn_over = 0, set(), False

    def _in(self, p: dict) -> bool:
        return self._window[0] <= p["position"] <= self._window[1]

    def _seen(self, ps: list[dict]) -> list[dict]:
        for p in ps:
            self.read[p["position"]] = p["text"]
        return [{"passage": p["position"], "text": p["text"]} for p in ps]

    def _read_page(self, page: int):
        lo, hi = page * self._page, (page + 1) * self._page - 1
        found = [p for p in self._all if lo <= p["position"] <= hi and self._in(p)]
        return self._seen(found) if found else {"error": f"page {page} is outside pages {list(self.pages)}"}

    @property
    def pages(self) -> range:
        return range(self._window[0] // self._page, self._window[1] // self._page + 1)

    def _read_passages(self, passage: int, before: int = 1, after: int = 1):
        lo, hi = passage - max(0, int(before)), passage + max(0, int(after))
        found = [p for p in self._all if lo <= p["position"] <= hi and self._in(p)]
        return self._seen(found) if found else {"error": "no passage there inside the allowed pages"}

    def _search_passages(self, query: str):
        found = [p for p in self._search(query, 20) if self._in(p)][:5]
        self.window_empty = self.window_empty or not found
        return self._seen(found) if found else {"error": "nothing found inside the allowed pages"}

    def _widen_search(self, query: str):
        if self.widened:
            return {"error": "widen_search was already used in this review"}
        if not self.window_empty:
            return {"error": "widen_search is allowed only after search_passages found nothing in the allowed pages"}
        self.widened = True
        found = self._search(query, 5)
        self.log.append({"widen_search": query, "found": [p["position"] for p in found]})
        return self._seen(found)

    def call(self, name: str, args: dict):
        """Run one tool call; returns the observation. Sets turn_over when the turn must end."""
        key = (name, tuple(sorted((k, str(v)) for k, v in args.items())))
        if key in self._turn:
            self.turn_over = True
            return {"error": "repeated call with the same arguments: the turn ends", "cached": self._cache.get(key)}
        if self._calls >= self._max:
            self.turn_over = True
            return {"error": f"at most {self._max} tool calls per turn"}
        self._calls += 1
        self._turn.add(key)
        if key in self._cache:
            return self._cache[key]
        tools = {"read_page": self._read_page, "read_passages": self._read_passages,
                 "search_passages": self._search_passages, "widen_search": self._widen_search,
                 "get_node": self._graph.get_node, "get_neighbors": self._graph.neighbors}
        if name not in tools:
            return {"error": f"unknown tool {name}"}
        try:
            out = tools[name](**args)
        except TypeError as e:
            out = {"error": f"bad arguments: {e}"}
        self._cache[key] = out
        return out


def _new_quote(quote: str, passage: int | None, tools: ReviewTools, critic_read: set[int]) -> bool:
    """The quote is in a passage the tools returned, and the critic had not read that passage."""
    if passage is None or not quote or passage in critic_read:
        return False
    return passage in tools.read and contains(tools.read[passage], quote)


def _quoted(quote: str, passage: int | None, tools: ReviewTools) -> bool:
    """The quote is in the cited passage. A quote that joins pieces of several passages (a table heading and one
    of its rows), with "...", "…" or " / " between them, holds when every piece is in a passage read in this
    review and one piece is in the cited passage. "|" is not a separator: it is part of a table row's text."""
    if passage is None or passage not in tools.read:
        return False
    parts = [p.strip() for p in re.split(r"\.\.\.|…|\s/\s", quote) if p.strip()]
    if len(parts) <= 1:
        return contains(tools.read[passage], quote)
    return (any(contains(tools.read[passage], p) for p in parts)
            and all(any(contains(t, p) for t in tools.read.values()) for p in parts))


def review(relation: dict, first: dict, critic_read: set[int], generator, critic, tools: ReviewTools,
           rounds: int, span_of, preload: int = 0) -> tuple[dict, list[dict]]:
    """(outcome, history). relation: {id, source, type, target, flags}; first: the round-1 verdict; critic_read:
    positions the critic has read; span_of(position) → {passage_ids, text}. outcome: {"result": accept | drop |
    needs_review, "reason", "type", "reversed", "span"}. preload > 0: the passages that close to the relation's
    passage and to the one the critic cited go to both agents as the relation's "context", read before turn 1."""
    history = [{"actor": "critic", "round": 0, **first}]
    rel = dict(relation)
    if preload:
        cited = first.get("passage") if isinstance(first.get("passage"), int) else None
        rel["context"] = tools.preload([relation.get("passage"), cited], preload)
    rejected = first.get("verdict") != "accept"
    for rnd in range(1, rounds + 1):
        tools.start_turn()
        move, steps = generator.debate_turn(rel, history, tools)
        history.append({"actor": "generator", "round": rnd, "steps": steps, **(move or {})})
        decision = (move or {}).get("decision")
        quote, passage = (move or {}).get("quote", ""), (move or {}).get("passage")
        if decision == "withdraw":
            if _quoted(quote, passage, tools):
                return {"result": "drop", "reason": f"withdrawn: {(move or {}).get('reason', '')}".strip()}, history
            return {"result": "needs_review", "reason": "withdraw without a quote from the allowed passages"}, history
        if decision == "revise":
            changed = bool(move.get("reverse")) or bool(
                move.get("type") and normalize(move["type"]) != normalize(rel["type"]))
            if not changed:
                decision = "defend"
            elif move.get("type") and normalize(move["type"]) != normalize(rel["type"]):
                rel["type"] = move["type"].strip().lower()
            if move.get("reverse"):
                rel["source"], rel["target"], rel["reversed"] = rel["target"], rel["source"], not rel.get("reversed")
        if decision == "defend":
            ok = _new_quote(quote, passage, tools, critic_read) if rejected else _quoted(quote, passage, tools)
            if not ok:
                return {"result": "needs_review", "reason": "defended without a quote the critic has not read"
                        if rejected else "defended without a quote from the allowed passages"}, history
        elif decision != "revise":
            return {"result": "needs_review", "reason": "the generator gave no decision"}, history
        tools.start_turn()
        verdict, steps = critic.debate_turn(rel, history, tools)
        verdict = verdict or {}
        history.append({"actor": "critic", "round": rnd, "steps": steps, **verdict})
        cited = verdict.get("passage")
        if verdict.get("verdict") == "accept" and _quoted(verdict.get("quote", ""), cited, tools):
            # after a reject, only a passage the critic had not read turns it into accept; a revised relation is a
            # new claim, which the critic may accept on the evidence it has
            if not rejected or decision == "revise" or cited not in critic_read:
                return {"result": "accept", "type": rel["type"], "reversed": bool(rel.get("reversed")),
                        "span": span_of(cited), "reason": verdict.get("fix_detail", "")}, history
        critic_read |= {p for p in tools.read}
        rejected = verdict.get("verdict") != "accept"  # an accept that failed the quote check is not a reject
    return {"result": "needs_review", "reason": f"{rounds} review rounds used"}, history
