---
name: edge-vocabulary
description: Use when choosing, revising or checking the type of a relation (edge) between two nodes.
---
# Relation types

A relation type is a short lowercase verb or verb phrase, read as "source <type> target".
Use the wording the passages use when they name the relation. Otherwise prefer a general type:

- `part-of`: the source is a component, section or member of the target.
- `instance-of`: the source is one specific case of the general concept in the target.
- `depends-on`: the source needs, uses or consumes the target.
- `constrains`: the source is a rule, limit or condition that applies to the target.
- `causes`: the source triggers, starts or produces the target.
- `defined-by`: the source is specified, issued or governed by the target.

Rules:
- The passages must state the relation; appearing in the same passage is not a relation.
- Use the direction the passages state; do not also add the reverse edge.
- Keep the language of the passages for free-text types; do not translate.
- Answer `none` when the passages state no relation between the two nodes.
