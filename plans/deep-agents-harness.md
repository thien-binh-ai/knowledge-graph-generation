# Plan: One Deep Agents harness per agent

Date: 2026-11-27 · Branch base: `feat/auto-approve-and-graph-fixes` · Approach: option A (hybrid), smallest version

## Purpose

A harness lets each agent look things up before it answers, instead of answering only from the text it is handed.

| Agent | Problem today | What the harness lets it do |
|---|---|---|
| **Generator** | Sees only the 20 nearest nodes, so it drafts duplicates | Search the graph and link to an existing node instead of drafting a new one |
| **Critic** | Reads only a 1–3 sentence span, so it reports false contradictions | Read the passages around the span before ruling |
| **Judge** | Sees only the first 20 facts of each node, so it can merge the wrong nodes | Open a candidate node and read all its facts before deciding |
| **Mapper** | Doesn't know how the graph names things, so searches miss | Look up node names to choose matching keywords |

## 1. What changes and what doesn't

- **Multi-agent loop:** the outbox stays the loop. Generate → verify (P4) → reject → revise (P5) → commit (P6) keeps its retries, parking, idempotency and the human review queue.
- **Domain interfaces:** `Generator`, `Critic`, `SameNodeJudge` and `SignalExtractor` stay as they are. Each harness adapter **subclasses today's adapter** and overrides only the methods that gain tools. Everything else, including prompts, parsing and `_span`, is inherited.
- **Writes:** tools only read. Writes stay in the application services, so no checkpointer is needed.
- **Switch:** `KG_DEEP_AGENTS=generator,critic,judge,mapper` enables harnesses one by one. Any agent not listed keeps its current adapter.

## 2. How one call works

One class, `Harness` in `src/kg/harness/runner.py`, is the only code that imports `deepagents` (see §8, Generalised harness):

```python
def run_agent(model, system: str, user: str, tools: list, result: type[BaseModel],
              skills: list[str] = (), pinned: list[str] = (), max_steps: int = 6) -> BaseModel:
    """Builds a deep agent with `tools` + a submit tool for `result`, runs it, returns the submitted result."""
```

What it does:

1. **Submit tool.** It adds `submit(result)`, whose argument schema is the `result` Pydantic model. When the model calls it with invalid arguments, LangChain returns the validation error to the model as a tool error, so the model can correct itself without extra code.
2. **Building the agent.** It builds the agent per call with `create_deep_agent(model, tools, system_prompt=system, skills=..., backend=StateBackend)`. The tools are closures over the call's data, such as scope ids or candidate ids, so the model never sees those values as arguments.
   `# shortcut: agent rebuilt per call; cache it if T7 shows build time matters next to the LLM calls.`
3. **Skill files.** It passes the skill files in memory, loaded once at import. The agent can read them but cannot change the real files.
4. **Running and limits.** It invokes the agent with `recursion_limit = 2 × max_steps`. The chat model's own `timeout` limits each model call.
5. **Result.** It returns the submitted object. If the run ends without a submit or hits the cap, it raises `RuntimeError`. The outbox then retries the event and later parks it (A15), as it does for an LLM outage today.
6. **Logging.** It logs one line per run: agent, steps, tools called, input and output tokens, duration, outcome. It never logs passage text.

The model is built with `chat_model(name)` in `src/kg/harness/chat_models.py`. It returns `ChatAnthropic` when `LLM_PROVIDER == "anthropic"`, otherwise `ChatOpenAI(base_url=LLM_BASE_URL, model=LLM_MODEL)`.

## 3. The four harnesses

| Agent | Adapter (subclass of) | Methods using the harness | Tools | Result model | Max steps |
|---|---|---|---|---|---|
| Generator | `HarnessGenerator(LlmGenerator)` | `generate`, `revise` | `search_nodes`, `get_node` (`node_tools`) | `Drafts(nodes, edges)`, `NodeOut` | 10 |
| Critic | `HarnessCritic(Critic)` | the LLM checks inside `verify_node` and `verify_edge` | `read_passages`, `search_passages` (`passage_tools`) | `NodeVerdict(contradiction, detail)`, `EdgeVerdict(supported, critique)` | 6 |
| Judge | `HarnessSameNodeJudge(LlmSameNodeJudge)` | `matches` | `get_node` over B1..Bn, by label or id (`node_tools`) | `Matches(same: list[bool])`, checked for length | 4 |
| Mapper | `HarnessSignalExtractor(LlmSignalExtractor)` | `extract` | `search_nodes` (`node_tools`) | `Signals(facts, keywords, invariants)` | 3 |

Notes on each:

- **Generator.**
  - The system prompt stays the Active PromptVersion, and `_GRANULARITY` stays in the user message as today. P11 and P12 are unchanged.
  - `revise_edge` and `regenerate` stay single calls. `regenerate` must stay comparable for the regression check (A5).
  - The tools wrap `GraphQueries.nearest_active_roots` and `GraphQueries.get_root`, which already exist.
- **Critic.**
  - Span retrieval and BERTScore are inherited unchanged, so P and R still refer to the same span.
  - `passage_tools` wraps `IntakeQueries.passages` and `search_passages`, and only returns passages from the same document version.
  - `propose_prompt` and `consolidate` stay single calls, because they have nothing to look up.
- **Judge.**
  - The judge call stays inside the graph lock (`commit_node.py:23`). That code already carries the comment "move out if commits queue up".
  - Capping the judge at 4 steps keeps the lock time bounded. T7 measures commit time.
- **Mapper.**
  - A cap of 3 steps, plus the fast model, keeps `mapping_fast_lane` quick.

## 4. Skills, for agents and for users

```
src/kg/harness/agent_skills/
  shared/edge-vocabulary/SKILL.md     relation types; when to answer "none"   → generator, critic
  critic/critique-rubric/SKILL.md     contradiction vs missing support          → critic
  judge/same-node-rules/SKILL.md      same concept vs only related, examples    → judge
  mapper/query-reading/SKILL.md       question → facts, keywords, invariants    → mapper
```

- **Agents:** each harness gets `skills=["/shared/", "/<agent>/"]`. The agent sees only each skill's name and description, and reads the full file when a task matches.
- **Users:** a mapping input that starts with `/name`, for example `/query-reading học bổng sinh viên`, pins that skill.
  - `receive_input` checks the name against `mapper/` and `shared/`. An unknown name returns 422 with the list of valid names.
  - The input is stored as typed. `map_input` strips the leading `/name` and passes it as `pinned=[name]`. No new column or migration is needed.
- **Listing skills:** `GET /skills` returns `name` and `description` for the mapper's skills. A small `list_skills()` helper reads the frontmatter.

## 5. Risks

| Risk | Mitigation |
|---|---|
| `deepagents` 0.7.x API changes between releases | Pin exact versions. Only `harness/runner.py` imports it. T1 checks the APIs used. |
| More model calls per interface call, so more cost and latency | Step caps. T7 compares against legacy before any default changes. |
| The local model (`qwen2.5:14b-instruct`) handles tool calls badly | Harnesses are opt-in. Don't enable them with that model. T1 notes whether it works. |
| `ChatAnthropic` may lack `effort` or the `server-side-fallback-2026-07-01` beta | T1 checks support. Refusal and `max_tokens` stop reasons raise, as today. |
| A judge harness holds the graph lock longer | Cap of 4 steps. Move the call out of the lock only if T7 shows commits queueing. |

## 6. Facts to check in T1

1. The `create_deep_agent` parameters: `model`, `tools`, `system_prompt`, `skills`, `backend`.
2. Skills with `StateBackend`: passing files in on invoke, and how source folder paths resolve.
3. The `pinned_skills` invoke key.
4. Whether the built-in write tools and the `task` tool can be removed. If they can't, confirm that writes stay in run state only.
5. Ending the run after `submit`: either `return_direct=True` or reading the last tool call.
6. How `recursion_limit` counts steps, and the error it raises.
7. `usage_metadata` for token logging.
8. Whether `langchain_core`'s fake chat models support `bind_tools`, for tests. If not, use a 5-line subclass.

## 7. Tasks

**T1. Dependencies and API check.**
- Pin `deepagents`, `langchain-anthropic` and `langchain-openai` in `pyproject.toml`, then run `uv lock`.
- Use a scratch script (not committed) to check every item in section 6 and record the results in section 8.
- **Done when** every item is confirmed or the plan is corrected.

**T2. `chat_models.py` and `harness/runner.py`.**
- Implement section 2, and add `DEEP_AGENTS` to `settings.py`.
- **Done when** unit tests with a fake model cover four cases:
  - a scripted submit returns the result
  - a run with no submit raises
  - the step cap raises
  - pinned skills reach the agent

**T3. Skills.**
- Add the four files in section 4, plus `list_skills()`.
- **Done when** a unit test checks that each skill's `name` matches its folder and its `description` is not empty.

**T4. Generator and critic adapters.**
- Implement the generator and critic rows of section 3.
- **Done when** `tests/integration/construction/` passes with both adapters and a scripted fake model, and no test is edited.

**T5. Judge and mapper adapters.**
- Implement the judge and mapper rows of section 3.
- **Done when** `test_commit_and_link.py` and `test_map_input.py` pass with both adapters.

**T6. Wiring and `/skill` commands.**
- `real_agents()` in `src/kg/worker.py` picks the harness adapter for each agent listed in `settings.DEEP_AGENTS`.
- Add the `/name` handling and `GET /skills` from section 4.
- **Done when**
  - an e2e test posts `/query-reading ...` and the mapper receives `pinned=["query-reading"]`
  - an unknown name returns 422
  - `uv run pytest` and `uv run lint-imports` pass

**T7. Comparison.**
- Run `samples/` with `KG_DEEP_AGENTS` empty, then with all four agents enabled.
- Record in section 8: accepted drafts, duplicate nodes after commit, held-out count, revisions per draft, tokens, time per batch, time per commit, and mapping latency.
- **Done when** the default for each agent is decided.

Order: T1 → T2 → T3 → (T4, T5) → T6 → T7.

## 8. Results

### T1 (2026-11-27): pinned versions and API checks

Pinned versions: `deepagents==0.7.42`, `langchain-anthropic==1.7.13`, `langchain-openai==1.8.5`. These brought in langchain 1.5.2, langgraph 1.2.24 and langchain-core 1.8.5.

| # | Check | Result |
|---|---|---|
| 1 | `create_deep_agent` parameters | Confirmed. It also takes `response_format`, so the result uses that instead of a custom submit tool. LangChain adds a response tool named after the Pydantic model and returns validation errors to the model. |
| 2 | Skills with `StateBackend` | Confirmed: `invoke({"files": {path: create_file_data(text)}})` with `skills=["/shared/", "/<agent>/"]`. |
| 3 | `pinned_skills` | Confirmed. The full skill text is inserted as a message before the first model call. An unknown name is ignored. |
| 4 | Removing built-in tools | `FilesystemMiddleware(tools=["ls", "read_file"])` leaves only those two file tools. The `task` tool (general-purpose subagent) is removed by registering a `HarnessProfile(general_purpose_subagent=...enabled=False)` per provider. The tools offered are now `ls`, `read_file`, the agent's own tools and the response tool. |
| 5 | Ending the run | The run ends with `structured_response` in the state. No `return_direct` is needed. |
| 6 | `recursion_limit` | Each tool round trip takes 4 graph steps. The limit is `4 × (max_steps + 1) + 1`. When it is hit, LangGraph raises `GraphRecursionError`, which `run_agent` turns into `RuntimeError`. |
| 7 | `usage_metadata` | Present on Anthropic replies. It is logged per run. |
| 8 | Fake model for tests | `GenericFakeChatModel` has no `bind_tools`. `tests/fakes.py` `ScriptedChatModel` adds it. |

What I found along the way:
- `ChatAnthropic` drops a forced `tool_choice` when thinking is on. Opus and Sonnet 5.5 don't accept a forced tool choice at all. The response tool is then optional for the model, and `run_agent` raises when it isn't called.
- `claude-3-5-haiku-latest` (the mapper model) has no model profile, so it uses the tool strategy. It worked in 3 of 4 real runs. In the fourth it ended without a result, and the outbox would retry that event.

### Real API runs (one call each, through `ANTHROPIC_BASE_URL`)

| Agent | Steps | Tools called | Tokens in/out | Time | Result |
|---|---|---|---|---|---|
| judge | 1 | none | 873 / 8 | 1.6 s | `[True, False]`: "Mức bố trí Quỹ X" was matched to "Quỹ X" and not to the council |
| critic | 2 | `read_file` (skill), `read_around` | 1799 / 166 | 5.6 s | It found the exception "trừ các chương trình liên kết" in the next passage, outside the span, and reported "tối thiểu 8%" vs "8%" |
| mapper | 2 | `search_graph` ×3 | ~1900 / ~120 | 2.5–3.1 s | It added the graph's own name "Quỹ học bổng khuyến khích học tập" to the keywords |
| generator | 2 | `read_file` (skill), `search_graph` ×2 | 1867 / 208 | 6.3 s | It linked the council to the existing fund as `node:<id>` instead of drafting a duplicate |

### Changes from sections 2–4 made while building

- **Result:** `response_format=<model>` replaces the hand-written `submit` tool.
- **Skills helpers:** these live in `kg/harness/skills.py`, which doesn't import deepagents, so the API doesn't load it. `GET /skills` is served at `GET /map/skills`.
- **Overridable steps:** `Critic` gained `_contradiction` and `_edge_check`, and `LlmSameNodeJudge` gained `_user` and `_verdicts`. These are overridable steps with no change in behaviour, so each harness overrides only the LLM step.
- **Edges to looked-up nodes:** `generate_drafts` now also accepts an edge end `node:<id>` for an Active node the agent found itself (via `graph.get_root`), not only nodes passed in `existing`.
- **`SignalExtractor.extract`:** it takes `pinned=()`. The JSON extractor ignores it.

### Generalised harness (2026-11-27)

The first build was tuned to one test case: tool docstrings and prompts named specific actions, the skills held the probe's own examples, and each adapter hand-wrote its own tools. It is now general:

- **Harness:** `src/kg/harness/runner.py` replaces `agent_run.py`. `Harness(name, model, system, max_steps).run(user, result, tools, system=, pinned=)` is one reusable agent, where `name` selects `agent_skills/<name>/`.
- **Shared tools:** generic tool factories over plain callables, shared by all agents:
  - `node_tools(search, get)` gives `search_nodes` (k ≤ 20) and `get_node` (≤ 50 facts, `node:` prefix accepted). The generator, judge and mapper use it.
  - `passage_tools(passages, search)` gives `read_passages` (≤ 3 before or after) and `search_passages` (k = 5), inside one document version. The critic uses it.
  - `vector_search(nearest, embedder)` turns any `nearest(vector, k)` query into a text search.
- **One instruction for all agents:** "the input may be incomplete; check with the tools what your answer depends on that the input does not show". Each adapter adds only a factual note on what its input leaves out (the critic's span is an excerpt; the graph may name concepts differently). No task text tells a model which tool to call.
- **Skills:** these no longer contain the probe's examples (scholarship fund, 8%, Vietnamese names). They state general rules: relation types, contradiction kinds including scope and dropped qualifiers, same-node rules, and query reading.

Real API runs on new inputs (a software-requirements graph in English, not seen before):

| Agent | Tools called | Result |
|---|---|---|
| judge | none | "Auth service" was matched to "Authentication service" (alias `auth`) and not to "Session token" |
| critic, node | `read_passages` | It found that the next passage exempts single sign-on, so "every login request" drops an exception |
| critic, edge | `read_passages` | "Logged-by audit service" is unsupported: the neighbouring passage covers only *failed* logins |
| generator | `search_nodes` | It linked the reset flow to the existing authentication service instead of drafting it again |
| mapper | none (3 of 3 runs) | It returned sensible keywords but didn't search, so it missed the graph's term "Session token". Haiku skips the optional tools. Measure this in T7; if it matters, try a stronger mapper model. |

T7 (comparison on `samples/`) is still to do.

## 9. Left out on purpose

These can be added later if T7 shows a need:
- **Splitting `commit_node` to move the judge out of the lock.**
- **A supervisor agent with subagents (option B).** Revisit if the outbox round trips between verify and revise dominate batch time. It would need a Postgres checkpointer and `interrupt_on`.
- **Frontend autocomplete for `/` commands.** For now, the 422 response lists the valid names.
- **Smaller items:**
  - per-agent timeout and step settings
  - a startup probe for tool calling
  - a deadline fallback for the mapper
  - labelled evaluation sets
  - extra tools: `node_sources`, `list_node_types`, `get_passages`
- **Moving `_GRANULARITY` into a skill.** It applies to every draft, so it stays in the prompt.
