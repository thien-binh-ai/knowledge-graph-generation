"""The generic Deep Agents harness, its tool factories and the four adapters, with a scripted chat model."""

import pytest
from pydantic import BaseModel

from kg.construction.domain.critique import Span
from kg.construction.infrastructure.harness_critic import HarnessCritic
from kg.construction.infrastructure.harness_generator import HarnessGenerator
from kg.graph.domain.knowledge_node import KnowledgeNode
from kg.graph.infrastructure.harness_judge import HarnessSameNodeJudge
from kg.mapping.infrastructure.harness_mapper import HarnessSignalExtractor
from kg.semantic.fakes import FakeEmbedder, FakeLlm
from kg.harness.runner import Harness, node_tools, passage_tools
from kg.harness.skills import SKILLS_ROOT, frontmatter, list_skills, skill_texts, split_command
from tests.fakes import ScriptedChatModel


class Out(BaseModel):
    answer: str


def lookup(q: str) -> str:
    """Look up q."""
    return "found"


def harness(*turns, name="judge", **kw):
    model = ScriptedChatModel(*turns)
    return Harness(name, model, "sys", **kw), model


def _seen(model) -> list[str]:
    """Every message text the model is sent, in order."""
    seen, original = [], model._generate

    def spy(messages, *a, **kw):
        seen.extend(str(m.content) for m in messages)
        return original(messages, *a, **kw)

    object.__setattr__(model, "_generate", spy)
    return seen


def test_tool_then_result():
    h, model = harness([("lookup", {"q": "x"})], [("Out", {"answer": "ok"})])
    assert h.run("hi", Out, [lookup]) == Out(answer="ok")
    assert set(model.offered[0]) == {"ls", "read_file", "lookup", "Out"}  # read-only files, no task/write/execute


def test_invalid_result_goes_back_to_the_model():
    h, _ = harness([("Out", {"wrong": 1})], [("Out", {"answer": "ok"})])
    assert h.run("hi", Out).answer == "ok"


def test_step_cap_raises():
    h, _ = harness(*[[("lookup", {"q": "x"})]] * 20, max_steps=2)
    with pytest.raises(RuntimeError, match="exceeded 2 steps"):
        h.run("hi", Out, [lookup])


def test_pinned_skill_and_run_system_prompt_reach_the_model():
    h, model = harness([("Out", {"answer": "ok"})], name="mapper")
    seen = _seen(model)
    h.run("hi", Out, pinned=["query-reading"], system="PROMPT v7")
    assert any('<skill name="query-reading"' in c for c in seen)
    assert "PROMPT v7" in seen[0]  # the system message comes first


def test_skills_are_well_formed():
    texts = skill_texts()
    assert texts, f"no skills under {SKILLS_ROOT}"
    for path, text in texts.items():
        meta = frontmatter(text)
        assert meta.get("name") == path.split("/")[2], path
        assert meta.get("description"), path
    assert [s["name"] for s in list_skills("mapper")] == ["edge-vocabulary", "query-reading"]


@pytest.mark.parametrize("text, expected", [
    ("/query-reading some words", ("query-reading", "some words")),
    ("some words", (None, "some words")),
    ("/query-reading", ("query-reading", "")),
    ("a/b c", (None, "a/b c")),
])
def test_split_command(text, expected):
    assert split_command(text) == expected


NODES = [{"id": f"n{i}", "name": f"node {i}", "type": "t", "aliases": [], "facts": [f"f{j}" for j in range(80)],
          "embedding": [0.0]} for i in range(30)]


def test_node_tools_cap_results_and_hide_extra_fields():
    search, get = node_tools(lambda q, k: NODES[:k], {n["id"]: n for n in NODES}.get)
    assert len(search("x", 99)) == 20
    assert set(search("x")[0]) == {"id", "name", "type"}
    node = get("node:n3")
    assert node["id"] == "n3" and len(node["facts"]) == 50 and "embedding" not in node
    assert "error" in get("missing")
    assert [t.__name__ for t in node_tools(get={}.get)] == ["get_node"]


def test_passage_tools_stay_inside_the_version():
    ps = [{"id": f"p{i}", "position": i, "text": f"s{i}"} for i in range(8)]
    read, search = passage_tools(ps, lambda q, k: ps[:k])
    assert [p["id"] for p in read("p4", before=9, after=1)] == ["p1", "p2", "p3", "p4", "p5"]
    assert "error" in read("elsewhere")[0]
    assert len(search("x")) == 5


class Graph:
    roots = [{"id": "11111111-1111-1111-1111-111111111111", "name": "Existing", "type": "t", "aliases": [],
              "facts": ["a fact"]}]

    def nearest_active_roots(self, vector, k):
        return self.roots[:k]

    def get_root(self, node_id):
        return next((r for r in self.roots if r["id"] == node_id), None)


def test_generator_links_to_a_node_it_found():
    node_id = Graph.roots[0]["id"]
    model = ScriptedChatModel(
        [("search_nodes", {"query": "existing"})],
        [("Drafts", {"nodes": [{"key": "a", "name": "New", "type": "t", "facts": ["f"]}],
                     "edges": [{"source": "a", "type": "depends-on", "target": f"node:{node_id}"}]})])
    seen = _seen(model)
    gen = HarnessGenerator(FakeLlm(), Harness("generator", model), Graph(), FakeEmbedder())
    nodes, edges = gen.generate("PROMPT v1", [{"id": "p", "position": 0, "text": "text"}], [])
    assert nodes[0]["name"] == "New" and nodes[0]["keywords"] == []
    assert edges == [{"source": "a", "type": "depends-on", "target": f"node:{node_id}", "quote": "", "passage": None}]
    assert "PROMPT v1" in seen[0]  # the Active PromptVersion is the system prompt


def test_generator_revise_drops_the_key():
    model = ScriptedChatModel([("Revised", {"node": {"key": "a", "name": "X", "type": "t", "facts": ["f"]}})])
    out = HarnessGenerator(FakeLlm(), Harness("generator", model), Graph(), FakeEmbedder()).revise(
        "PROMPT", {"name": "X"}, {"kind": "contradiction", "detail": "d"}, [])
    assert out == {"name": "X", "type": "t", "facts": ["f"], "keywords": [], "invariants": []}


class Intake:
    ps = [{"id": f"p{i}", "position": i, "text": f"sentence {i}"} for i in range(6)]

    def passages(self, document_id, version, ids=None):
        return self.ps

    def search_passages(self, document_id, version, vector, k):
        return self.ps[:k]


def test_critic_reads_around_the_span():
    model = ScriptedChatModel([("read_passages", {"passage_id": "p2", "after": 1})],
                              [("NodeVerdict", {"contradiction": True, "detail": "x vs y"})])
    seen = _seen(model)
    critic = HarnessCritic(Intake(), FakeEmbedder(), None, FakeLlm(), Harness("critic", model))
    assert critic._contradiction({"facts": ["x"]}, Span(("p2",), "sentence 2"), "d", 1) == "x vs y"
    assert any("sentence 3" in c for c in seen)  # the passage after the span reached the model


def node(id, facts):
    return KnowledgeNode(id=id, state="Active", name=id, type="t", facts=[{"text": f} for f in facts])


@pytest.mark.parametrize("ref", ["B1", "b1", "x"])
def test_judge_opens_an_entry_by_label_or_id(ref):
    nodes = [node("x", [f"fact {i}" for i in range(30)]), node("y", ["other"])]
    model = ScriptedChatModel([("get_node", {"node_id": ref})], [("Matches", {"same": [True, False]})])
    seen = _seen(model)
    assert HarnessSameNodeJudge(FakeLlm(), Harness("judge", model)).matches({"name": "x rule"}, nodes) == [True, False]
    assert any("fact 29" in c for c in seen)  # past the 20-fact summary


def test_judge_rejects_a_wrong_count():
    nodes = [node("x", ["a"]), node("y", ["b"])]
    model = ScriptedChatModel([("Matches", {"same": [True]})])
    with pytest.raises(ValueError):
        HarnessSameNodeJudge(FakeLlm(), Harness("judge", model)).matches({"name": "A"}, nodes)


def test_mapper_returns_signals():
    model = ScriptedChatModel([("search_nodes", {"query": "q"})], [("Signals", {"keywords": ["q", "Existing"]})])
    mapper = HarnessSignalExtractor(FakeLlm(), Harness("mapper", model), Graph(), FakeEmbedder())
    assert mapper.extract("q?", ["query-reading"]) == {"facts": [], "keywords": ["q", "Existing"], "invariants": []}


def test_each_tool_call_is_logged_with_args_and_result(caplog):
    h, _ = harness([("lookup", {"q": "needle"})], [("Out", {"answer": "ok"})])
    with caplog.at_level("INFO", logger="kg.harness.tools"):
        h.run("hi", Out, [lookup])
    lines = [r.getMessage() for r in caplog.records if r.name == "kg.harness.tools"]
    assert len(lines) == 1, lines  # the response tool is the answer, not a tool call
    assert "agent=judge" in lines[0] and "step=1 tool=lookup" in lines[0]
    assert '"q": "needle"' in lines[0] and "result=found" in lines[0]


def test_parallel_tool_calls_get_distinct_steps_in_the_trace():
    h, _ = harness([("lookup", {"q": "a"}), ("lookup", {"q": "b"})], [("Out", {"answer": "ok"})])
    trace = []
    h.run("hi", Out, [lookup], trace=trace)
    assert sorted(t["step"] for t in trace) == [1, 2]
    assert {t["args"]["q"] for t in trace} == {"a", "b"} and all(t["result"] == "found" for t in trace)


def test_every_skill_frontmatter_parses_as_yaml():  # a bad one is skipped by the harness without an error
    import yaml
    from pathlib import Path

    for f in Path(SKILLS_ROOT).rglob("SKILL.md"):
        meta = yaml.safe_load(f.read_text().split("---")[1])
        assert isinstance(meta, dict) and meta.get("name") and meta.get("description"), f
