# Plan: Verify agent

Date: 2026-11-30 · Replaces the 2026-11-27 plan, which had verify search for its own targets and forbade any
comparison. Companion plan: `assistant-agent.md`.

## 1. Purpose

Given the target node the mapper found and the data the user wrote, decide whether the user reaches that
target: **true**, **false** or **unknown**. The agent builds the decision as an abstract syntax tree (AST)
over the target's own conditions, compares each condition with the user's data, and returns the tree.

Verify does not search the graph for targets and does not write the reply to the user.

## 2. Place in the flow

```
User: data + question
 → Mapper (Agent 3)    finds the target node(s)
 → Verify (this plan)  target + user data → AST → true / false / unknown
 → Assistant           writes the reply (see assistant-agent.md)
```

## 3. Input

The Assistant's tool `verify(target_ids)` passes the ids of the mapper's candidates; the user's message comes
from the chat turn. There is no separate request model.

When the mapper returns several targets (for example every level of one scheme), verify builds one tree per
target. When it returns NoMatch, verify still receives the nearest nodes; a target with no condition that
bears on the question gets result `unknown` with the reason, never a guess.

## 4. What the agent does

1. **Read the conditions.** `get_node(target)` for all its facts and invariants. `get_neighbors(target)` and
   follow the relations that carry conditions: `requires`, `accepts-level`, and the parent through
   `has-level` / `has-type` / `part-of` (through a table node too). `get_node` on each of those for their
   invariants, for example the score range of a level the target requires.
2. **Build the AST.** Inner nodes are operators, leaves are variables or constants:

   | Node | Meaning |
   |---|---|
   | `and`, `or`, `not` | combine conditions |
   | `<`, `<=`, `>`, `>=`, `=`, `!=` | compare a variable with a constant |
   | `in` | a variable is one of a set of values |
   | `var` | a quantity the condition names (from the node) |
   | `const` | a number, value or set (from the node) |

   - The target's own conditions and its parent's general conditions are joined by `and`.
   - Alternative combinations (a target reached by one row of a table or another) are joined by `or`.
   - Operators, constants and variable names come from the node's invariants and rules only.
3. **Bind the user's data.** For each `var`, find the value in the user's message. A value the user did not
   give stays unbound.
4. **Evaluate.** The agent itself compares each leaf and combines the results, three-valued:

   | | rule |
   |---|---|
   | leaf | `unknown` when the variable is unbound, when the node has no condition for it, or when the rule is words that cannot be compared |
   | `and` | `false` if any child is `false`; else `true` if all are `true`; else `unknown` |
   | `or` | `true` if any child is `true`; else `false` if all are `false`; else `unknown` |
   | `not` | swaps `true` and `false`; `unknown` stays |

   A missing value is `unknown`, never `false`.

## 5. Output

```python
class Leaf(BaseModel):
    node_id: str
    condition: str        # the invariant or rule, quoted exactly from node_id
    var: str              # the quantity it constrains
    user_value: str       # quoted exactly from the user's message; "" when not given
    result: str           # true | false | unknown
    reason: str           # one short clause ("85 is under 90", "not given")

class Branch(BaseModel):
    op: str               # and | or | not
    source: str           # what the branch is: "own conditions", "row: <quoted row>", "parent: <node name>"
    children: list["Branch | Leaf"]
    result: str

class VerifyResult(BaseModel):
    target_id: str
    tree: Branch
    result: str           # the root's result
```

## 6. Checks done by code (no computation)

Code never evaluates a condition. It only checks the shape and the quotes, and sends a failing result back
to the agent as a tool error so it can correct it (as the submit tool does):

- the result matches the schema; every `result` is `true`, `false` or `unknown`;
- every `Leaf.condition` is, after trimming whitespace, one of the facts or invariants of `Leaf.node_id`, and
  `node_id` is an Active node;
- every non-empty `Leaf.user_value` occurs in the user's message.

This stops invented conditions and invented numbers without touching the comparison.

## 7. Rules (no hardcoding)

- No node names, types, quantities, thresholds or units in code, prompts or skills.
- The skill describes the method in general terms, with no example taken from an uploaded document.
- Which relations to follow is the agent's decision; code only caps the steps.
- A condition the node does not have is `unknown`. The agent does not borrow a condition from another node
  with a similar name: a missing range is a graph fault, fixed at build time.

## 8. Where it plugs in

No new module. Everything it needs already exists: the Assistant's `get_node` (with invariants) and
`get_neighbors` tools, and the harness, which sends a result that fails validation back to the agent.

| Piece | File |
|---|---|
| `Leaf`, `Branch`, `VerifyResult` with the quote check as validators | `src/kg/api/chat.py` |
| Tool `verify(target_ids)`: one `Harness("verify", …)` run per target, tools `get_node`, `get_neighbors` | `src/kg/api/chat.py` |
| Skill | `src/kg/harness/agent_skills/verify/build-and-evaluate/SKILL.md` |

The harness is named `"verify"`, which does not clash with Agent 2's `verify_node_draft` /
`verify_edge_draft` in `kg.construction`.

## 9. Tests

| # | Test | Kind |
|---|---|---|
| V1 | Quote check: an exact condition and a value from the message pass; an altered condition, a value not in the message, or an unknown node is sent back | unit |
| V2 | Shape check: a result outside true/false/unknown, or a malformed tree, is sent back | unit |
| V3 | Scripted run on a fake graph with made-up names: one target with two alternative rows and a parent condition gives the tree and result expected | unit |
| V4 | No-hardcode: code, prompt and skill contain no node name, type or term from the sample documents | unit |
| V5 | Live: true, false and unknown cases on at least two different processes from the uploaded documents | manual |

The three-valued combination is the agent's job; it is checked in the live runs, not by code.

## 10. Open points

- A level whose range sits only in a differently named node (today "Giỏi (điểm học tập)") gives `unknown`
  until the build fixes the merge. Fixing it is graph work, not verify work.
- Rules written as words (about a quarter of invariants) give `unknown` and become questions for the user.
