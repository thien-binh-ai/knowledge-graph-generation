---
name: answer-from-graph
description: Use when writing the answer to a user's question from the nodes ask_graph returned.
---
# Answering from the graph

1. Read the candidates in score order. A candidate answers the question only if one of its facts states it.
2. Quote or closely paraphrase the facts you use, and name the node each one comes from.
3. If the question has several parts, answer each from the node that covers it; ask_graph again for a part
   no candidate covers, with that part alone as the question.
4. When nothing answers it (state NoMatch, or no fact covers the question), say the graph does not contain
   the answer and list the nearest nodes by name, so the user can rephrase or upload the missing document.
5. Do not explain scores unless asked. Do not invent facts, numbers or document names.
