"""Agent 4, verify: does the user's data reach a target node? One model call per target.

Code reads the target's conditions from the graph and numbers them: the target's own facts and invariants, the
invariants of the levels it names (requires / accepts-level), and its parents' general rules (has-level /
has-type / part-of, one more step through a table or set node). The model builds the tree over those numbers,
compares each leaf with the user's value and combines the results. Code does not evaluate any condition: it
checks that every leaf cites a listed condition and quotes a value from the user's message, and sends a result
that fails back to the model once with the problems.

Numbering the conditions keeps the reply short (a number per leaf instead of the quoted text), which is what
made one verify run take ~25 s with the agent harness and ~2-10 s here.
"""

import json

from kg.api.verify_result import Branch, Leaf, VerifyResult, quote_problems
from kg.semantic.llm_anthropic import AnthropicLlm
from kg.shared import settings

HIER = ("has-level", "has-type", "part-of")
CONDITION_LINKS = ("requires", "accepts-level")
RESULT = {"t": "true", "f": "false", "u": "unknown"}

SYSTEM = """Decide whether the user's data reaches the target, using only the numbered conditions and the user's message.

Tree: inner node {"op": "and"|"or"|"not", "r": "t"|"f"|"u", "children": [...]}; leaf {"c": <condition number>, "var": <the quantity>, "v": <the user's value, copied exactly from the message, or "">, "r": "t"|"f"|"u"}.

Shape: the root is "and" of the target's own requirements and the parent's requirements on the user. When the target can be reached in alternative ways (rows of a table, either/or), those ways are one "or", each way an "and" with one leaf per part of the row (a row naming two quantities gives two leaves). Leave out what is not a requirement on the user's data: amounts, quotas, dates, deadlines, procedure, who decides, and rules for a kind of programme the user did not say they are in.

Leaves:
- A row part that names a level of a quantity: compare the user's value with that level. Each "level" condition belongs to the level named in its brackets and defines that level only: use it only for a row part naming that same level, never for another level of the quantity. When a condition for that level gives its range, compare with the range; when none is listed for it, cite the row and compare the user's value with the level's name: "t" when the user gave that same level, "f" when the user gave a different level of that quantity, "u" when the user gave a number and no range is listed for that level.
- A level condition that reads "at least <level>" (">= <level>") is met by that level and every higher one of the same scale; read the order of the levels from the rows.
- A row part listing several accepted levels: "t" when the user's level is one of them, "f" when it is another level.
- Other conditions: "t" or "f" when the value and the condition compare.
- "u" when the user gave no value for it. A missing value is "u", never "f".

Combine: and is "f" if any child is "f", "t" if all are "t", else "u"; or is "t" if any child is "t", "f" if all are "f", else "u". Reply with JSON only: {"tree": <tree>, "r": <root result>}."""


def conditions(graph, target_id: str) -> list[dict]:
    """Numbered conditions of a target, each text once: [{n, node_id, node, role, text}]."""
    texts: set[str] = set()
    out: list[dict] = []

    def add(node: dict, role: str, items: list[str]) -> None:
        for t in items:
            if t.strip() and t not in texts:
                texts.add(t)
                out.append({"n": len(out) + 1, "node_id": node["id"], "node": node["name"], "role": role, "text": t})

    target = graph.get_root(target_id)
    if target is None:
        return []
    add(target, "target", [*target["invariants"], *target["facts"]])
    relations = graph.relations_of(target["id"])
    for rel in relations:
        if rel["direction"] == "out" and rel["type"] in CONDITION_LINKS and (level := graph.get_root(rel["node_id"])):
            add(level, "level", level["invariants"])  # the rows naming it are the target's own facts
    parents = []
    for rel in relations:
        if rel["direction"] == "in" and rel["type"] in HIER and (parent := graph.get_root(rel["node_id"])):
            parents.append(parent)  # a table or set node, and the concept above it
            parents += [p for up in graph.relations_of(parent["id"]) if up["direction"] == "in" and up["type"] in HIER
                        and (p := graph.get_root(up["node_id"]))]
    for parent in parents:
        add(parent, "parent", parent["invariants"] or parent["facts"])
    return out


def to_result(target_id: str, reply: dict, numbered: list[dict]) -> VerifyResult:
    """The model's compact tree as a VerifyResult, each leaf carrying the condition text and its node."""
    by_n = {c["n"]: c for c in numbered}

    def build(t: dict):
        if "op" in t:  # the model's own result for the branch: code does not combine
            return Branch(op=str(t["op"]).lower(), children=[build(c) for c in t.get("children", []) if isinstance(c, dict)],
                          result=RESULT.get(str(t.get("r", "u")).lower(), "unknown"))
        c = by_n.get(t.get("c"), {"node_id": "", "text": f"<no condition {t.get('c')}>"})
        return Leaf(node_id=c["node_id"], condition=c["text"], var=str(t.get("var", "")),
                    user_value=str(t.get("v", "")), result=RESULT.get(str(t.get("r", "u")).lower(), "unknown"))

    root = reply.get("tree") if isinstance(reply.get("tree"), dict) else {"op": "and", "children": []}
    root = root if "op" in root else {"op": "and", "children": [root]}  # a lone leaf becomes and(leaf)
    root = {**root, "r": root.get("r", reply.get("r", "u"))}
    return VerifyResult(target_id=target_id, tree=build(root), result=RESULT.get(str(reply.get("r", "u")).lower(), "unknown"))


def verify(graph, target_id: str, message: str, llm=None) -> VerifyResult:
    """One target: numbered conditions → one model call → checked tree. A second call only when the first
    result cites a condition that is not listed or a value that is not in the message."""
    numbered = conditions(graph, target_id)
    if not numbered:
        return VerifyResult(target_id=target_id, tree=Branch(op="and", children=[], result="unknown"),
                            result="unknown")
    llm = llm or AnthropicLlm(model=settings.CHECK_CLAUDE_MODEL, effort="low")
    listing = "\n".join(f"{c['n']}. [{c['role']}: {c['node']}] {c['text']}" for c in numbered)
    user = f"User's message:\n{message}\n\nConditions:\n{listing}"
    texts: dict[str, list[str]] = {}
    for c in numbered:
        texts.setdefault(c["node_id"], []).append(c["text"])
    result = to_result(target_id, llm.complete_json(SYSTEM, user), numbered)
    if problems := quote_problems(result, texts.get, message):
        again = f"{user}\n\nYour previous answer had these problems; answer again without them:\n" + "\n".join(problems)
        result = to_result(target_id, llm.complete_json(SYSTEM, again), numbered)
    return result


def compact(result: VerifyResult) -> dict:
    """The result as the assistant reads it: the tree with the condition, value and result of each leaf."""
    def view(b):
        if isinstance(b, Leaf):
            return {"condition": b.condition, "quantity": b.var, "user_value": b.user_value, "result": b.result}
        return {"op": b.op, "result": b.result, "children": [view(c) for c in b.children]}
    return {"target_id": result.target_id, "result": result.result, "tree": view(result.tree)}


def dumps(results: list[VerifyResult]) -> str:
    return json.dumps([compact(r) for r in results], ensure_ascii=False)


def _relevant(b) -> list[Leaf]:
    """The leaves that explain a branch's result. Through an `or`, only the alternatives that matter: the one that is
    true; or, when it is unknown, those not already false; or, when every way fails, the way with fewest failures.
    It reads the results verify gave; it decides none."""
    if isinstance(b, Leaf):
        return [b]
    if b.op != "or":
        return [x for c in b.children for x in _relevant(c)]
    ways = [_relevant(c) for c in b.children]
    if b.result == "true":
        return next((w for c, w in zip(b.children, ways) if c.result == "true"), [])
    if b.result == "unknown":
        return [x for c, w in zip(b.children, ways) if c.result != "false" for x in w]
    return min(ways, key=lambda w: sum(x.result == "false" for x in w), default=[])


def digest(graph, results: list[VerifyResult]) -> dict:
    """What the reply needs, by meaning: per target its result, what is met, what fails and what is still missing,
    and the missing values every target shares, said once. Names come from the graph (name, aliases, what it is part
    of) so the writer can name it the way a person would."""
    targets = []
    for r in results:
        node = graph.get_root(r.target_id) or {"name": "", "aliases": []}
        part_of = [x["name"] for x in graph.relations_of(r.target_id) if x["direction"] == "in" and x["type"] in HIER]
        leaves = _relevant(r.tree)
        view = lambda x: {"quantity": x.var, "condition": x.condition, "user_value": x.user_value}  # noqa: E731
        targets.append({"name": node["name"], "aliases": node["aliases"][:4], "part_of": part_of, "result": r.result,
                        "met": [view(x) for x in leaves if x.result == "true"],
                        "not_met": [view(x) for x in leaves if x.result == "false"],
                        "missing": [view(x) for x in leaves if x.result == "unknown"]})
    shared = set.intersection(*[{m["condition"] for m in t["missing"]} for t in targets]) if len(targets) > 1 else set()
    common = [m for m in targets[0]["missing"] if m["condition"] in shared] if shared else []
    for t in targets:
        t["missing"] = [m for m in t["missing"] if m["condition"] not in shared]
    return {"targets": targets, "missing_for_all": common}


def _way(b) -> list[Leaf]:
    """The leaves of the one way to reach a branch that is closest: through an `or`, the way that is true, else the
    open way with the fewest leaves not yet true. It reads the results verify gave; it decides none."""
    if isinstance(b, Leaf):
        return [b]
    if b.op != "or":
        return [x for c in b.children for x in _way(c)]
    ways = [(c, _way(c)) for c in b.children]
    true = [w for c, w in ways if c.result == "true"]
    if true:
        return true[0]
    open_ = [w for c, w in ways if c.result != "false"] or [w for _, w in ways]
    return min(open_, key=lambda w: sum(x.result != "true" for x in w), default=[])


def checklist(result: VerifyResult) -> list[Leaf]:
    """What the user still has to meet to reach a target, in tree order: the leaves of the closest way that are not
    yet true, each condition once. Empty when the target is reached."""
    seen, out = set(), []
    for leaf in _way(result.tree):
        key = (leaf.condition, leaf.var)
        if leaf.result != "true" and key not in seen:
            seen.add(key)
            out.append(leaf)
    return out
