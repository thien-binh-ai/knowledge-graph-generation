---
name: same-node-rules
description: Use when deciding whether a new entry and an existing node are the same knowledge-graph node.
---
# Same node or not

Same node (true):
- both name the same concept or entity: synonyms, abbreviations, translations or spelling variants;
- one only states a property of the other, such as a rule, amount, threshold, deadline or condition
  ("the limit of X", "the deadline for X" and "X" are one node);
- their facts describe the same thing.

Different nodes (false):
- distinct things that are related: an organisation and what it produces, a rule and its issuer,
  a process and its inputs;
- a general concept and a specific instance of it that has facts of its own;
- the same name used for different things in different contexts, shown by facts that cannot both hold.

Ignore differences in the type label. When names and the summary are not enough, open the node and
compare the full facts.
