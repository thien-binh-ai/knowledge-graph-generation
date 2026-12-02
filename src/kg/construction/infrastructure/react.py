"""One ReAct turn over a JSON-only LLM: each step is {"thought", "action": {"tool", "args"}} or {"thought", "final"}.
The tools object (domain/edge_review.ReviewTools) caps calls and ends the turn on a repeated call."""

import json

from kg.semantic.ports import LlmGateway

TOOLS = (
    "Tools (pages are groups of consecutive passages; all reads stay inside the allowed pages):\n"
    "- read_page(page)\n- read_passages(passage, before, after): passages around one passage number\n"
    "- search_passages(query)\n- get_node(node_id)\n- get_neighbors(node_id)\n"
    "- widen_search(query): the whole document; once per review, only after search_passages found nothing\n"
    'Reply with one step: {"thought": str, "action": {"tool": str, "args": {...}}} to call a tool, or '
    '{"thought": str, "final": {...}} to answer. Quote passages word for word and give their number.'
)


def turn(llm: LlmGateway, system: str, user: str, tools) -> tuple[dict | None, list[dict]]:
    """(final answer or None, steps [{thought, action, observation}])."""
    steps: list[dict] = []
    while True:
        log = "\n".join(f"Thought: {s['thought']}\nAction: {json.dumps(s['action'], ensure_ascii=False)}\n"
                        f"Observation: {json.dumps(s['observation'], ensure_ascii=False)}" for s in steps)
        reply = llm.complete_json(system, f"{user}\n\n{TOOLS}\n\nSteps so far:\n{log or '(none)'}")
        thought = str(reply.get("thought", ""))
        if isinstance(reply.get("final"), dict):
            steps.append({"thought": thought, "final": reply["final"]})
            return reply["final"], steps
        action = reply.get("action") if isinstance(reply.get("action"), dict) else {}
        args = action.get("args") if isinstance(action.get("args"), dict) else {}
        observation = tools.call(str(action.get("tool", "")), args)
        steps.append({"thought": thought, "action": {"tool": action.get("tool"), "args": args},
                      "observation": observation})
        if tools.turn_over:
            return _decide(llm, system, user, steps), steps


_DECIDE = ("The tools are closed for this turn. Decide now from the observations above. Reply with "
           '{"thought": str, "final": {...}} only.')


def _decide(llm: LlmGateway, system: str, user: str, steps: list[dict]) -> dict | None:
    """The tool budget is spent: one more call, with no tool allowed, for the decision the turn owes. A turn
    that ended on searching alone was counted as no decision, and sent sound relations to a person."""
    log = "\n".join(f"Thought: {s.get('thought', '')}\nAction: {json.dumps(s.get('action'), ensure_ascii=False)}\n"
                    f"Observation: {json.dumps(s.get('observation'), ensure_ascii=False)}" for s in steps)
    reply = llm.complete_json(system, f"{user}\n\nSteps so far:\n{log}\n\n{_DECIDE}")
    final = reply.get("final") if isinstance(reply.get("final"), dict) else None
    if final is not None:
        steps.append({"thought": str(reply.get("thought", "")), "final": final, "forced": True})
    return final
