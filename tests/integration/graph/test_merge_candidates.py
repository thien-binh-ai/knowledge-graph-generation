"""The merge Judge sees a node of the same name even when the 10 nearest nodes are others of its scale."""

from kg.graph.domain.knowledge_node import KnowledgeNode, facts_from
from kg.graph.infrastructure.sql_repositories import SqlGraphUnitOfWork, core_name
from kg.semantic.fakes import FakeEmbedder

DOC = "01a22200-0000-7000-8000-0000000000d0"


def node(i: int, name: str, fact: str) -> KnowledgeNode:
    n = KnowledgeNode.create(f"01a22200-0000-7000-8000-{i:012d}", None, name, "level",
                             facts_from([fact], DOC, 1, ["01a22200-0000-7000-8000-0000000000aa"]), [], [], "agent")
    n.embedding = FakeEmbedder().embed([f"{name}: {fact}"])[0]
    return n


def test_core_name_drops_the_qualifier():
    assert core_name("Top  Level (score of a term)") == "top level" and core_name("") == ""


def test_a_same_name_node_outside_the_ten_nearest_is_a_candidate(db):
    # rows of one scale share the probe's wording; the node of the same name from another document does not
    row = "standing range points grade letter scale yearly"
    scale = [node(i, f"Step{i} (yearly standing)", f"{row} {i}") for i in range(1, 12)]
    target = node(50, "Top (term score)", "the plan needs a top term score")
    with SqlGraphUnitOfWork(db, "fake-bow") as uow:
        for n in [*scale, target]:
            uow.nodes.save(n)
    probe = FakeEmbedder().embed([f"Top (yearly standing): {row} 0"])[0]
    with SqlGraphUnitOfWork(db, "fake-bow") as uow:
        plain = [n.name for n, _ in uow.nodes.similar(probe, 0.0)]
        named = [n.name for n, _ in uow.nodes.similar(probe, 0.0, "Top (yearly standing)")]
    assert "Top (term score)" not in plain  # the ten nearest are the other levels of the scale
    assert named[:10] == plain and named[-1] == "Top (term score)"


def test_same_name_matches_whole_words_only():
    from kg.graph.infrastructure.sql_repositories import same_name
    assert same_name("level a", "level a")
    assert same_name("level a", "plan level a") and same_name("plan level a", "level a")
    assert not same_name("level a", "level ab")      # not a whole word
    assert not same_name("top", "top plan")          # a one-word name only matches an equal one
    assert not same_name("", "level a")


def test_a_node_whose_name_adds_words_is_a_candidate(db):
    row = "standing range points grade letter scale yearly"
    scale = [node(100 + i, f"Step{i} (yearly standing)", f"{row} {i}") for i in range(1, 12)]
    target = node(150, "Grant Top Tier (term score)", "the grant needs a top term score")
    with SqlGraphUnitOfWork(db, "fake-bow") as uow:
        for n in [*scale, target]:
            uow.nodes.save(n)
    probe = FakeEmbedder().embed([f"Top Tier (yearly standing): {row} 0"])[0]
    with SqlGraphUnitOfWork(db, "fake-bow") as uow:
        names = [n.name for n, _ in uow.nodes.similar(probe, 0.0, "Top Tier (yearly standing)")]
    assert names[-1] == "Grant Top Tier (term score)"
