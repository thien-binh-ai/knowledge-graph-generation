"""Agent 2's node check: each fact against its own window; a verbatim fact needs no BERTScore."""

from kg.construction.infrastructure.critic import Critic
from kg.semantic.fakes import FakeEmbedder, FakeScorer


class Intake:
    """Passages far apart: no 1–3 sentence window holds facts from both ends."""

    def __init__(self, texts):
        self.ps = [{"id": f"p{i}", "position": i, "text": t} for i, t in enumerate(texts)]

    def passages(self, document_id, version, ids=None):
        return self.ps

    def search_passages(self, document_id, version, vector, k):
        e = FakeEmbedder()
        from kg.semantic.ports import cosine

        ranked = sorted(self.ps, key=lambda p: -cosine(vector, e.embed([p["text"]])[0]))
        return [{**p, "cosine": 1.0} for p in ranked[:k]]


class Llm:
    def complete_json(self, system, user):
        return {"contradiction": False}


class CountingScorer(FakeScorer):
    def __init__(self):
        super().__init__()
        self.calls = 0

    def score(self, candidate, reference):
        self.calls += 1
        return super().score(candidate, reference)


FAR = ["Level A needs grade X and grade Y.", "Filler one.", "Filler two.", "Filler three.", "Filler four.",
       "The amount of level A is 120% of the standard amount.", "Filler five.", "Filler six.", "Filler seven.",
       "Level A takes at most 10% of the slots."]


def critic(texts, scorer=None):
    return Critic(Intake(texts), FakeEmbedder(), scorer or CountingScorer(), Llm())


def test_facts_from_passages_far_apart_all_pass():
    facts = [FAR[0], FAR[5], FAR[9]]
    v = critic(FAR).verify_node({"name": "Level A", "facts": facts}, "d", 1)
    assert v.p == 1.0
    assert {"p0", "p5", "p9"} <= set(v.span.passage_ids)  # provenance covers every fact's window


def test_a_fact_no_passage_states_still_fails_the_draft():
    facts = [FAR[0], "Level A is paid monthly in gold coins to every applicant."]
    v = critic(FAR).verify_node({"name": "Level A", "facts": facts}, "d", 1)
    assert v.p < 0.9  # the weakest fact decides


def test_verbatim_fact_skips_bertscore_even_with_table_separators():
    scorer = CountingScorer()
    row = "Level A | grade X | grade Y"
    texts = ["Level A grade X grade Y", "Filler."]
    v = critic(texts, scorer).verify_node({"name": "Level A", "facts": [row]}, "d", 1)
    assert (v.p, v.r) == (1.0, 1.0)
    assert scorer.calls == 0


def test_verbatim_part_of_a_longer_passage_keeps_full_recall():
    table = "Level A grade X grade Y Level B grade Z grade W Level C grade V grade U"
    v = critic([table, "Filler."]).verify_node({"name": "Level A", "facts": ["Level A grade X grade Y"]}, "d", 1)
    assert (v.p, v.r) == (1.0, 1.0)  # one level's rows of a table listing all levels


def test_recall_still_scores_paraphrased_facts():
    texts = ["Level A needs grade X and grade Y and also a signed form and a fee paid.", "Filler."]
    v = critic(texts).verify_node({"name": "Level A", "facts": ["Grade X is what level A needs"]}, "d", 1)
    assert v.r < 0.9  # a paraphrase that drops most of its passage still fails recall


def test_span_prefers_the_window_holding_the_fact_word_for_word():
    texts = ["Office K pays scholarship B to its students.", "Filler one.", "Filler two.", "Filler three.",
             "Office K pays scholarship A to its students."]
    fact = "Office K pays scholarship A to its students."
    v = critic(texts).verify_node({"name": "Scholarship A", "facts": [fact]}, "d", 1)
    assert v.span.passage_ids == ("p4",)  # not the near-identical sentence about scholarship B


def test_edge_window_holds_a_fact_of_each_end():
    texts = ["Level A amount is 120% of the base.", "Filler one.", "Filler two.",
             "Table T: Level A needs grade X; Level B needs grade Y.", "Filler three."]
    a = {"name": "Level A", "facts": ["Level A amount is 120% of the base.", "Level A needs grade X"]}
    x = {"name": "Grade X", "facts": ["Table T: Level A needs grade X"]}
    passages = [{"id": f"p{i}", "position": i, "text": t} for i, t in enumerate(texts)]
    shown = critic(texts).evidence(a, x, passages)
    assert [p["id"] for p in shown] == ["p1", "p2", "p3", "p4"]  # around the table row holding both ends


def test_a_row_repeated_in_two_tables_is_matched_in_the_drafts_own_table():
    row = "Top | Score: 90 to 100 | Letter: A"
    texts = ["Items are rated as follows:", row, "Filler one.", "Filler two.", "Terms are ranked by average:", row]
    c = critic(texts)
    first = c.verify_node({"name": "Top", "facts": [row]}, "d", 1)
    own = c.verify_node({"name": "Top", "facts": [row]}, "d", 1, scope=["p4", "p5"])
    assert own.span.passage_ids == ("p5",)  # the row of the table the draft came from
    assert first.span.passage_ids in (("p1",), ("p5",))  # without a scope either twin may be taken
