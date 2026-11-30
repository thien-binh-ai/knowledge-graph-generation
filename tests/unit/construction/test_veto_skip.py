"""The node contradiction veto runs only when a fact is paraphrased or the draft adds invariants."""

from kg.construction.infrastructure.critic import Critic
from kg.semantic.fakes import FakeEmbedder, FakeScorer
from tests.unit.construction.test_critic_per_fact import Intake

TEXTS = ["Plan A costs 10 a month.", "Filler one.", "Filler two."]


class CountingLlm:
    def __init__(self):
        self.calls = 0

    def complete_json(self, system, user):
        self.calls += 1
        return {"contradiction": False}


def check(candidate):
    llm = CountingLlm()
    Critic(Intake(TEXTS), FakeEmbedder(), FakeScorer(), llm).verify_node(candidate, "d", 1)
    return llm.calls


def test_verbatim_facts_without_invariants_skip_the_veto():
    assert check({"name": "Plan A", "facts": ["Plan A costs 10 a month."], "invariants": []}) == 0


def test_a_paraphrased_fact_runs_the_veto():
    assert check({"name": "Plan A", "facts": ["Each month plan A is priced at 10."], "invariants": []}) == 1


def test_invariants_run_the_veto_even_when_facts_are_verbatim():
    assert check({"name": "Plan A", "facts": ["Plan A costs 10 a month."], "invariants": ["price = 10"]}) == 1
