"""Agent 4's result: a tree of the target's conditions, each compared with the user's value, and the code checks
on it (shape and quotes only; code never evaluates a condition)."""

from pydantic import BaseModel, field_validator


RESULTS = ("true", "false", "unknown")


def _lower(v):  # "OR", "True": the same word in another case is not another value
    return v.strip().lower() if isinstance(v, str) else v


class Leaf(BaseModel):
    """One condition of a target, compared with the user's value by the verify agent."""
    node_id: str  # the node the condition is quoted from
    condition: str  # a fact or invariant of node_id, quoted exactly
    var: str  # the quantity it constrains
    user_value: str = ""  # quoted exactly from the user's message; "" when not given
    result: str  # true | false | unknown
    reason: str = ""  # one short clause ("85 is under 90", "not given")

    _norm = field_validator("result", mode="before")(_lower)


class Branch(BaseModel):
    op: str  # and | or | not
    source: str = ""  # what the branch is: own conditions, one row of a table, the parent's conditions
    children: list["Branch | Leaf"]
    result: str  # true | false | unknown

    _norm = field_validator("op", "result", mode="before")(_lower)


class VerifyResult(BaseModel):
    target_id: str
    tree: Branch
    result: str  # the root's result

    _norm = field_validator("result", mode="before")(_lower)


def _leaves(b: Branch):
    for c in b.children:
        yield from (_leaves(c) if isinstance(c, Branch) else [c])


def _branches(b: Branch):
    yield b
    for c in b.children:
        if isinstance(c, Branch):
            yield from _branches(c)


def quote_problems(result: VerifyResult, node_texts, message: str) -> list[str]:
    """What the code checks in a verify result; it never evaluates a condition. node_texts(id) gives the facts and
    invariants of an Active node, or None. A non-empty list is sent back to the agent to correct."""
    problems = []
    if result.result not in RESULTS:
        problems.append(f"result {result.result!r} must be one of {RESULTS}")
    for b in _branches(result.tree):
        if b.op not in ("and", "or", "not") or b.result not in RESULTS:
            problems.append(f"branch {b.op!r} / {b.result!r}: op is and|or|not and result is one of {RESULTS}")
    said = " ".join(message.split())
    for leaf in _leaves(result.tree):
        texts = node_texts(leaf.node_id)
        if texts is None:
            problems.append(f"no Active node {leaf.node_id!r}")
        elif " ".join(leaf.condition.split()) not in {" ".join(t.split()) for t in texts}:
            problems.append(f"condition {leaf.condition!r} is not a fact or invariant of node {leaf.node_id}, "
                            "quoted exactly")
        if leaf.result not in RESULTS:
            problems.append(f"leaf result {leaf.result!r} must be one of {RESULTS}")
        if leaf.user_value.strip() and " ".join(leaf.user_value.split()) not in said:
            problems.append(f"user_value {leaf.user_value!r} is not in the user's message, quoted exactly")
    return problems
