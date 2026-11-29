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
- `requires`: the target is a condition the source needs: the source is granted, reached or applied only
  when the target holds.
- `has-level`: the target is one named level, grade, rank or category of the source concept, or the named
  set of those levels; a table that lists levels as rows has each of them.
- `accepts-level`: at least one of the source's alternative criteria accepts the target level; the target is
  sufficient in that combination, not required in every one.
- `has-type`: the target is one kind of the general concept in the source, named with the same head noun.

`requires` is only for a condition every way of reaching the source needs; with alternatives use `accepts-level`.
A table that lists levels links to each with `has-level`; the level does not also point back with `defined-by`.
`requires` is never used for "its amount is computed from"; that is a fact, or a relation named for it.

Rules:
- The passages must state the relation; appearing in the same passage is not a relation.
- Use the direction the passages state; do not also add the reverse edge.
- Keep the language of the passages for free-text types; do not translate.
- Answer `none` when the passages state no relation between the two nodes.
