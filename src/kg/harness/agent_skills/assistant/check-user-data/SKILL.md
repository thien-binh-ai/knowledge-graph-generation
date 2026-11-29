---
name: check-user-data
description: Use when the user gives their own data (scores, amounts, dates, counts, statuses) and asks what they qualify for, reach or are allowed to do.
---
# Checking the user's data against the graph

1. Write down the user's data as they gave it: each value with what it measures and its scale, if they said it.
2. Find the targets: ask_graph with the question, then get_node on the best candidates. A target that has
   levels, grades or categories lists them through get_neighbors; walk to each one, so none is missed.
3. For each target, collect every condition, with get_node (all facts) and get_neighbors:
   - the general conditions of the target itself;
   - the conditions of each level (its criteria, often a combination of levels of other quantities);
   - for every level a condition names, the node that defines its range (follow `defined-by` or similar
     relations; when there is none, ask_graph for that level and its quantity).
4. Compare the user's values with the conditions yourself, recording in points the node of each fact you use:
   - a value inside a defined range satisfies that level;
   - when no node defines the scale for one of the user's values, do not assume one: ask the user which level
     that value is, or use a defined scale only if a node says it applies to that quantity;
   - a condition about something the user did not mention is open, not met and not failed.
5. Before you answer, you must call get_node on the target concept itself (the node the levels belong to)
   and read all its facts: its general conditions (minimum amounts, limits on every item, exclusions,
   standards)
   are there. List each one you find as an open question unless the user's data already settles it. Never
   write that you did not check the general conditions.
6. Answer as someone who knows the documents would tell the user, in the reply's fields:
   - message: what their data reaches, and why, in one or two sentences (value, level, result);
   - details: what the data rules out with the condition that fails, the outcome of each case when one missing
     value decides between them ("if X then A"), and the other open conditions, one short sentence each;
   - question: the one question that would settle the rest.
   Never stop at "check the original document" when a question to the user would decide it.
