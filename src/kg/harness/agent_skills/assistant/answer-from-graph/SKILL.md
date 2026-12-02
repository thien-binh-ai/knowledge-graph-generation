---
name: answer-from-graph
description: Use when writing the answer to a user's question from the nodes ask_graph returned.
---
# Answering from the graph

1. Read the candidates in score order. A candidate answers the question only if one of its facts states it.
2. Say the facts you use in plain sentences, as a person who knows the rules would. Never mention the graph,
   nodes, tools or scores in the answer; record the node each fact comes from in the result's node field.
3. A level, type or category answers only with its parent: follow incoming has-level, has-type or part-of up to
   the concept it belongs to (through a table or set node), get_node it, and add its general conditions. Then
   open every node it links to with requires or accepts-level and give the range or criteria those nodes state
   next to the level's name. A level node alone is never the whole answer.
4. If the question has several parts, answer each from the node that covers it; ask_graph again for a part
   no candidate covers, with that part alone as the question.
5. When nothing answers it (state NoMatch, or no fact covers the question), say only that the documents do
   not contain it. Do not list near or related nodes.
6. Do not explain scores unless asked. Do not invent facts, numbers or document names.
