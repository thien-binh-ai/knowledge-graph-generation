"""The Deep Agents harness all agents run on (plans/deep-agents-harness.md §2). The only module importing deepagents.

A Harness is one agent: a name (its skills folder), a model, a role prompt and a step cap. Each `run` is one short
loop: the model calls the read-only tools the caller passes, may read or be pinned skills from
agent_skills/shared/ and agent_skills/<name>/, and ends with a result validated against a Pydantic model.
Runs never write: callers persist the result, so a failed run is retried by the outbox like an LLM outage.

The tool factories below are generic: they take plain callables, so any agent over any graph or document can
reuse them, and this layer imports no module context.
"""

import itertools
import json
import logging
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass

from langchain.agents.structured_output import ToolStrategy
from deepagents import FilesystemMiddleware, GeneralPurposeSubagentProfile, HarnessProfile, create_deep_agent
from deepagents import register_harness_profile
from deepagents.backends.utils import create_file_data
from langchain.agents.middleware import AgentMiddleware
from langchain_core.language_models import BaseChatModel
from langgraph.errors import GraphRecursionError
from pydantic import BaseModel

from kg.harness.skills import skill_texts
from kg.shared import usage as token_usage

log = logging.getLogger("kg.harness")
tool_log = logging.getLogger("kg.harness.tools")  # one line per tool call: agent, run, tool, args, result, time
_registered: set[str] = set()
_ANSWER = ("The input above may be incomplete. Before you answer, use the tools to check anything your answer "
           "depends on that the input does not show. Then answer once through the {result} tool.")
_MAX_FACTS = 50  # per node returned by get_node; keeps one tool result small


def _no_subagents(model: BaseChatModel) -> None:
    """Drop the built-in general-purpose subagent and its `task` tool: a harness is one focused agent."""
    provider = model._get_ls_params().get("ls_provider") or ""
    if provider not in _registered:
        register_harness_profile(provider, HarnessProfile(
            general_purpose_subagent=GeneralPurposeSubagentProfile(enabled=False)))
        _registered.add(provider)


def _short(value, limit: int = 300) -> str:
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, default=str)
    text = " ".join(text.split())
    return text if len(text) <= limit else f"{text[:limit]}… (+{len(text) - limit} chars)"


class _ToolCallLog(AgentMiddleware):
    """Logs every tool call the model makes in one run: what it asked for and what came back."""

    def __init__(self, agent: str, run_id: str, trace: list | None = None):
        super().__init__()
        self.agent, self.run_id, self.trace = agent, run_id, trace
        self._steps = itertools.count(1)  # next() is atomic; parallel tool calls run in threads

    def wrap_tool_call(self, request, handler):
        step = next(self._steps)
        call = request.tool_call
        started = time.monotonic()
        try:
            result = handler(request)
        except Exception as e:
            tool_log.warning("agent=%s run=%s step=%d tool=%s args=%s error=%r", self.agent, self.run_id, step,
                             call["name"], _short(call.get("args", {})), e)
            if self.trace is not None:
                self.trace.append({"step": step, "tool": call["name"], "args": call.get("args", {}),
                                   "error": repr(e), "ms": int((time.monotonic() - started) * 1000)})
            raise
        content = getattr(result, "content", result)
        if self.trace is not None:
            try:
                value = json.loads(content) if isinstance(content, str) else content
            except ValueError:
                value = content
            self.trace.append({"step": step, "tool": call["name"], "args": call.get("args", {}), "result": value,
                               "ms": int((time.monotonic() - started) * 1000)})
        tool_log.info("agent=%s run=%s step=%d tool=%s args=%s ms=%d result=%s", self.agent, self.run_id, step,
                      call["name"], _short(call.get("args", {})), (time.monotonic() - started) * 1000, _short(content))
        return result


@dataclass(frozen=True)
class Harness:
    name: str  # also the skills folder: agent_skills/<name>/
    model: BaseChatModel
    system: str = ""  # role prompt; a run may pass its own (e.g. the Active PromptVersion)
    max_steps: int = 6  # tool round trips per run

    def run(self, user: str, result: type[BaseModel], tools: list | tuple = (), *, system: str | None = None,
            pinned: list[str] | tuple = (), trace: list | None = None) -> BaseModel:
        """One run; returns the validated result, raises RuntimeError when the run ends without one.
        `trace`, if given, receives one {step, tool, args, result | error, ms} per tool call, as they happen."""
        _no_subagents(self.model)
        folders, run_id = ("/shared/", f"/{self.name}/"), uuid.uuid4().hex[:8]
        agent = create_deep_agent(
            self.model, list(tools), system_prompt=system if system is not None else self.system,
            # ToolStrategy: a result that fails validation goes back to the agent as a tool error to correct.
            # With the provider's native structured output (the default for Claude) it raised instead.
            response_format=ToolStrategy(result), skills=list(folders),
            middleware=[FilesystemMiddleware(tools=["ls", "read_file"]),  # read-only: no write, edit or execute
                        _ToolCallLog(self.name, run_id, trace)],
        )
        files = {p: create_file_data(t) for p, t in skill_texts().items() if p.startswith(folders)}
        started, outcome, messages = time.monotonic(), "error", []
        try:
            state = agent.invoke(
                {"messages": [{"role": "user", "content": f"{user}\n\n{_ANSWER.format(result=result.__name__)}"}],
                 "files": files, "pinned_skills": list(pinned)},
                config={"recursion_limit": 4 * (self.max_steps + 1) + 1},  # 4 graph steps per round trip, +1 answer
            )
            messages = state["messages"]
            if state.get("structured_response") is None:
                outcome = "no_result"
                raise RuntimeError(f"{self.name} agent ended without a result")
            outcome = "ok"
            return state["structured_response"]
        except GraphRecursionError as e:
            outcome = "step_cap"
            raise RuntimeError(f"{self.name} agent exceeded {self.max_steps} steps") from e
        finally:
            calls = [c["name"] for m in messages for c in (getattr(m, "tool_calls", None) or [])]
            usage = [m.usage_metadata for m in messages if getattr(m, "usage_metadata", None)]
            details = [u.get("input_token_details") or {} for u in usage]
            cache_read = sum(d.get("cache_read", 0) or 0 for d in details)
            cache_write = sum(d.get("cache_creation", 0) or 0 for d in details)
            # LangChain's input_tokens already include the cached ones; store them apart, as the SDK reports them
            token_usage.record(self.name, getattr(self.model, "model", None) or getattr(self.model, "model_name", "") or "",
                               sum(u.get("input_tokens", 0) for u in usage) - cache_read - cache_write,
                               sum(u.get("output_tokens", 0) for u in usage), cache_read, cache_write)
            log.info("agent=%s run=%s outcome=%s steps=%d tools=%s in_tokens=%d out_tokens=%d seconds=%.1f",
                     self.name, run_id, outcome, sum(1 for m in messages if m.type == "ai"), ",".join(calls),
                     sum(u.get("input_tokens", 0) for u in usage), sum(u.get("output_tokens", 0) for u in usage),
                     time.monotonic() - started)


def vector_search(nearest: Callable[[list[float], int], list[dict]], embedder) -> Callable[[str, int], list[dict]]:
    """Adapt a `nearest(vector, k)` query to text: `search(query, k)`."""
    return lambda query, k: nearest(embedder.embed([query])[0], k)


def node_tools(search: Callable[[str, int], list[dict]] | None = None,
               get: Callable[[str], dict | None] | None = None) -> list:
    """search_nodes and/or get_node over any node store; nodes are dicts with id, name, type, aliases, facts."""
    tools = []
    if search:
        def search_nodes(query: str, k: int = 10) -> list[dict]:
            """Existing nodes nearest in meaning to `query` (id, name, type), best first; k is at most 20."""
            return [{f: n[f] for f in ("id", "name", "type") if f in n} for n in search(query, max(1, min(k, 20)))]

        tools.append(search_nodes)
    if get:
        def get_node(node_id: str) -> dict:
            """One existing node with its aliases and facts. Pass the id or label exactly as the input or
            search_nodes shows it; a "node:" prefix is accepted."""
            node = get(node_id.strip().removeprefix("node:"))
            if node is None:
                return {"error": f"no node {node_id!r}"}
            return {**{f: node[f] for f in ("id", "name", "type", "aliases") if f in node},
                    "facts": list(node.get("facts", []))[:_MAX_FACTS]}

        tools.append(get_node)
    return tools


def passage_tools(passages: list[dict], search: Callable[[str, int], list[dict]] | None = None) -> list:
    """read_passages (around one passage) and optionally search_passages, both inside one document version."""
    by_id = {p["id"]: p for p in passages}
    by_pos = {p["position"]: p for p in passages}
    view = lambda p: {"id": p["id"], "position": p["position"], "text": p["text"]}  # noqa: E731

    def read_passages(passage_id: str, before: int = 1, after: int = 1) -> list[dict]:
        """Passages of the same document around `passage_id`, in reading order; before and after are at most 3."""
        centre = by_id.get(passage_id)
        if centre is None:
            return [{"error": f"no passage {passage_id!r} in this document version"}]
        lo, hi = centre["position"] - max(0, min(before, 3)), centre["position"] + max(0, min(after, 3))
        return [view(p) for i in range(lo, hi + 1) if (p := by_pos.get(i))]

    tools = [read_passages]
    if search:
        def search_passages(query: str) -> list[dict]:
            """The 5 passages of the same document version nearest in meaning to `query`."""
            return [view(p) for p in search(query, 5)]

        tools.append(search_passages)
    return tools
