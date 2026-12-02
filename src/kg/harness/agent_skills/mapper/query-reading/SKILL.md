---
name: query-reading
description: Use when turning a user's question or statement into facts, keywords and invariants for graph search.
---
# Reading a query

- **facts**: each statement the input asserts, as written. A pure question asserts none.
- **keywords**: the terms that identify what the input is about. When a search shows the graph names
  the same concept differently, add the graph's name as well; keep the input's own terms.
- **invariants**: the variables the input refers to (a quantity, limit, date or setting) and any
  requirement it states about them ("X must be under N").

Keep the input's language; never translate. Do not add keywords found neither in the input nor in the graph.
