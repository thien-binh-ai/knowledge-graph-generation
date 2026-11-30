---
name: build-and-evaluate
description: "Use when deciding whether the user's data reaches one target node; build the target's conditions as a tree, compare each with the user's value, and return true, false or unknown."
---
# Building and evaluating a target's conditions

## 1. Read the conditions

1. get_node on the target: all its facts and invariants.
2. get_neighbors on the target, and follow only the relations that carry conditions:
   - what the target `requires` or `accepts-level`: get_node on each, for its own invariants (the range or
     criteria of that level);
   - its parent, through an incoming `has-level`, `has-type` or `part-of` (through a table or set node too):
     get_node on the parent, for the general conditions that apply to every member.
3. Stop there. Do not search for other nodes, and do not read conditions from a node you did not reach this way.

## 2. Build the tree

- Inner nodes are `and`, `or`, `not`. Leaves are single conditions.
- Join the target's own conditions and the parent's general conditions with `and`.
- When the target can be reached in alternative ways (several rows of a table, "either ... or ..."), put each
  way in its own `and` branch, and join the ways with `or`.
- A leaf holds one condition: the fact or invariant it comes from, quoted exactly as get_node returned it,
  the node it comes from, and the quantity it constrains.
- One fact may state several conditions (a row that names two levels): make one leaf per condition, each
  quoting the same fact.
- Give each branch a short `source`: the target's own conditions, the quoted row it stands for, or the parent's
  name.

## 3. Bind the user's values

- For each leaf, find the value the user gave for its quantity, and quote it exactly from the user's message.
- A value the user did not give stays empty. Never assume one, and never take it from the graph.
- When the user's value and the condition use different words for the same quantity, bind it only when a fact
  you read says they are the same; otherwise leave it empty.

## 4. Evaluate

For each leaf, compare the user's value with the condition and set `result`, with a short `reason`:

- `true` or `false` when the value and the condition can be compared;
- `unknown` when the value is empty, when the node gives no condition you can compare with it (no range, no
  set of values), or when the condition is a rule in words with no measurable value.

Then combine, from the leaves up:

| | result |
|---|---|
| `and` | `false` if any child is `false`; else `true` if every child is `true`; else `unknown` |
| `or` | `true` if any child is `true`; else `false` if every child is `false`; else `unknown` |
| `not` | `true` and `false` swap; `unknown` stays `unknown` |

A missing value is `unknown`, never `false`. The root's result is the answer.

## 5. Answer

Return VerifyResult: the target's id, the tree, and the root's result. Every leaf's condition must be quoted
exactly from its node and every non-empty value exactly from the user's message; a result that breaks this is
sent back to you to correct.
