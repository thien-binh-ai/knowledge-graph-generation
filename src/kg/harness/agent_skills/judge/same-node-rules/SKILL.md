---
name: same-node-rules
description: Use when deciding whether a new entry and an existing node are the same knowledge-graph node.
---
# Same node or not

Same node (true):
- both name the same concept or entity: synonyms, abbreviations, translations or spelling variants;
- one is only a single property of the other, such as one rule, amount, threshold, deadline or condition,
  with no identity of its own ("the limit of X", "the deadline for X" and "X" are one node);
- their facts describe the same thing;
- both are the same level, grade or category of the same quantity or scale, also when one document only
  uses it as a condition and another defines its range or criteria;
- a level one document only uses and the level of the same name another document defines, when a fact says
  the quantity is determined or classified under that document or scale; decide every level of that scale
  the same way.

Different nodes (false):
- distinct things that are related: an organisation and what it produces, a rule and its issuer,
  a process and its inputs;
- a general concept and a specific instance of it that has facts of its own;
- the same name used for different things in different contexts, shown by facts that cannot both hold;
- the same level name on two different quantities or scales;
- two different levels, grades, ranks, types or categories of one concept (its first and third level);
- a named level, subtype or category and its parent concept, even when the level repeats the parent's rules;
- a concept and its table or multi-step procedure.

Ignore differences in the type label. When names and the summary are not enough, open the node and
compare the full facts.
