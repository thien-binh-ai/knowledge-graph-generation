"""Window embeddings are cached: a repeated window is not embedded again, and the chosen span is unchanged."""

from kg.construction.infrastructure.critic import Critic
from kg.semantic.fakes import FakeEmbedder, FakeScorer
from tests.unit.construction.test_critic_per_fact import Intake, Llm

TEXTS = ["Plan A covers region north.", "Plan A costs ten a month.", "Plan B covers region south.",
         "Plan B costs twenty a month.", "Filler one.", "Filler two."]


class Counting(FakeEmbedder):
    def __init__(self):
        self.texts = []

    def embed(self, texts):
        self.texts += texts
        return super().embed(texts)


def spans(critic):
    return [critic.verify_node({"name": "Plan A", "facts": [f]}, "d", 1).span
            for f in ("Plan A is priced at ten monthly.", "Plan A is priced at ten each month.")]


def test_a_window_already_embedded_is_not_embedded_again_and_the_span_is_the_same():
    counted = Counting()
    cached = Critic(Intake(TEXTS), counted, FakeScorer(), Llm())
    first, second = spans(cached)
    windows = [t for t in counted.texts if t in {s.text for s in (first, second)} or ". " in t]
    assert len(windows) == len(set(windows))  # each window text embedded once over both checks
    fresh = [Critic(Intake(TEXTS), FakeEmbedder(), FakeScorer(), Llm()) for _ in range(2)]
    assert (first, second) == (spans(fresh[0])[0], spans(fresh[1])[1])  # same result as without the cache
