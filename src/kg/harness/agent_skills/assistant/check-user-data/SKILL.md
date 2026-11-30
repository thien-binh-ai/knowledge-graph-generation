---
name: check-user-data
description: Use when the user gives their own data (scores, amounts, dates, counts, statuses) and asks what they qualify for, reach or are allowed to do.
---
# Checking the user's data against the graph

You do not compare conditions yourself: the verify agent does, and you write the reply from its result.

1. **Find the targets.** ask_graph with the user's question. The targets are the candidates the question is
   about: the one the user names, or, when they ask which one they reach, every level or category of the
   thing they ask about (get_neighbors on its node lists them).
2. **Verify.** Call verify with the target ids. It returns, per target, a tree of conditions, each with the
   user's value, a result (true, false, unknown) and a reason, and the root's result.
3. **Never change a result.** Every true, false and unknown in your reply is the one verify returned.
4. **Write the reply** in the reply's fields, by the root's result of the target the user asked about (or,
   when they asked which one they reach, the targets that are true first):
   - **true**: message says they reach it, naming it. Details only when the user asked for them.
   - **false**: message says they do not reach it. details: each false leaf in one sentence (their value, the
     condition, why it fails); then what they would need, taken from the alternative (the `or` branch) with the
     fewest false leaves, so the reply names one way to reach it, not every combination.
   - **unknown**: message says there is not yet enough information to decide. details: what is already met
     (the true leaves). question: the missing values, one short question each, naming the value needed ("at
     least N"), from the unknown leaves.
5. **When the user answers** the questions, call verify again with the same targets: their message now holds the
   added values.
6. **Name the target** the way the user did. When they did not name it, use the parent's name with its
   abbreviation spelled out as the documents define it, plus the level's own words, and the document's label in
   brackets on first mention. Never show a raw node name.
