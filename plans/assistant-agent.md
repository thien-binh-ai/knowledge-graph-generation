# Plan: Assistant agent — replying from the mapper and verify results

Date: 2026-11-30 · Companion plan: `verify-agent.md`.

## 1. Purpose

The Assistant is the agent behind the chat window (`src/kg/api/chat.py`). This plan covers one kind of turn:
the user gives their own data and asks whether it reaches something the documents describe. The Assistant
calls the mapper and verify, then writes the reply from their results. It does not compare conditions itself.

Other turns (plain questions, uploads, status) keep the current behaviour.

## 2. Flow

```
User: data + question
 1. Assistant → mapper     ask_graph(question): the target node(s)
 2. Assistant → verify     verify(question, targets): one tree per target, true / false / unknown
 3. Assistant              writes the reply (§4) from the mapper and verify results
 4. If unknown             the user answers the questions → back to step 2 with the added data
```

The Assistant decides that a turn is this kind when the user gives values of their own and asks what they
reach, qualify for or are allowed to do (the skill `check-user-data` already describes this case).

## 3. What the Assistant receives

| From | Content |
|---|---|
| Mapper | the target node(s) the question is about, with name, aliases and score |
| Verify | per target: the tree, each leaf's condition, value, result and reason, and the root result |

The Assistant must not change any `true`, `false` or `unknown` it receives.

## 4. The reply

Three parts, chosen by the root result:

| Root | Part 1 | Part 2 | Part 3 |
|---|---|---|---|
| `true` | Reached | — | — |
| `false` | Not reached | which leaves are false, and why | what the user needs to reach it |
| `unknown` | Not enough information yet | what is already met | one question per unknown leaf |

- **Part 2 (false):** each false leaf in one plain sentence: the user's value, the condition, why it fails.
- **Part 3 (false):** the values the user would need, from the `or` branch with the fewest false leaves, so
  the reply names one way to reach the target, not every combination.
- **Part 3 (unknown):** each unknown leaf becomes one short question, naming the value expected ("at least
  15 credits").
- Several targets: one short block per target, the reached ones first.

The reply keeps the layout already in place: a short lead line, then a list when there are three or more
details (`compose` / `layout` in `chat.py`).

## 5. Naming the target

The user must recognise what the reply is about, so the target is named in their terms:

1. **The user's own words first.** If the user names it ("the excellence scholarship"), the reply uses that.
2. **Otherwise a full name from the graph:** the parent's name, with its abbreviation spelled out from the
   document's own abbreviation list, plus the level's description from the node's name or aliases
   ("study scholarship, Good level").
3. **Never a raw node name** such as "Loại II (HBHT)". The level's own label may follow in brackets on first
   mention, so the user can find it in the document ("study scholarship, Good level (Loại II)").

The same rules apply to any document: names come from the question, the graph and the document's
abbreviation list.

## 6. Changes

| Piece | Change | File |
|---|---|---|
| Tool `verify(target_ids)` | new: runs the verify agent, returns `VerifyResult` per target | `src/kg/api/chat.py` |
| Prompt `SYSTEM` | the three-part reply (§4) and the naming rules (§5); never alter a verify result | `src/kg/api/chat.py` |
| Skill `check-user-data` | calls mapper then verify; writes the reply from their results instead of comparing itself | `src/kg/harness/agent_skills/assistant/check-user-data/SKILL.md` |
| `compose` | when verify ran, the reply's status must match the root it returned (true → answered, unknown → needs_info), or the reply is not shown | `src/kg/api/chat.py` |

## 7. Tests

| # | Test | Kind |
|---|---|---|
| A1 | A reply whose status differs from the verify root is not shown | unit |
| A2 | Live: true, false and unknown cases on two different processes; the three parts and the naming read by a person | manual |

The reply's wording and the naming rules are prompt text, so they are checked in the live runs.

## 8. Order of work

1. Result models, quote check and the `verify` tool (verify plan §8, V1–V4).
2. Assistant prompt, skill and the status check in `compose` (this plan §6, A1).
3. Live runs V5 and A2.
