"""Phases 2 and 4: relation checks without an LLM. Generic names only."""

import pytest

from kg.construction.domain.edge_checks import contains, mentions, quote_flags, structural_problem

A = {"name": "Plan A (PA)", "aliases": []}
B = {"name": "Region B", "aliases": ["the B region"]}
T = {"name": "Plan table", "aliases": []}
P = {"position": 4, "text": "Plan A covers Region B; see the table."}


def ends(a="a", b="b"):
    return frozenset({a}), frozenset({b})


def check(type="covers", quote="Plan A covers Region B", passage=P, e=None, links=()):
    return structural_problem(type, A, B, quote, passage, e or ends(), list(links))


def test_a_supported_edge_passes():
    assert check() is None


def test_self_loop_is_dropped():
    assert check(e=(frozenset({"a"}), frozenset({"a", "x"}))) == ("self-loop: both ends are the same node", False)


@pytest.mark.parametrize("type", ["", "none", "N/A"])
def test_placeholder_type_goes_back(type):
    assert check(type=type) == ("no relation type", True)


@pytest.mark.parametrize("quote,passage", [("", P), ("Plan A covers Region B", None)])
def test_missing_quote_or_passage_is_rejected(quote, passage):
    assert check(quote=quote, passage=passage)[0].startswith("the relation needs a quote")


def test_quote_must_be_in_its_passage():
    assert check(quote="Plan A excludes Region B")[0] == "the quote is not in passage [4]"


def test_quote_match_ignores_accents_case_and_spacing():
    assert contains("Đơn  vị   ĐÀO tạo", "don vi dao tao")


def test_reverse_of_an_existing_hierarchy_edge():
    links = [(frozenset({"b"}), "has-level", frozenset({"a"}))]
    assert check(type="has-level", links=links)[0].startswith("direction")


def test_has_type_points_from_the_general_concept():
    general, kind = {"name": "Scheme"}, {"name": "Scheme for X"}
    problem = structural_problem("has-type", kind, general, "q", {"position": 0, "text": "q"}, ends(), [])
    assert problem[0].startswith("direction")
    assert structural_problem("has-type", general, kind, "q", {"position": 0, "text": "q"}, ends(), []) is None


def test_shortcut_past_an_intermediate_node_is_dropped():
    links = [(frozenset({"a"}), "has-level", frozenset({"t"})), (frozenset({"t"}), "has-level", frozenset({"b"}))]
    assert check(type="has-level", links=links) == ("shortcut: an intermediate node already links them with has-level",
                                                    False)


def test_free_text_types_are_not_checked_for_direction():
    links = [(frozenset({"b"}), "covers", frozenset({"a"}))]
    assert check(links=links) is None


def test_names_abbreviations_and_aliases_count_as_mentions():
    assert mentions("PA applies in the B region.", A) and mentions("PA applies in the B region.", B)
    assert not mentions("Nothing here.", A)


V = {"verdict": "accept", "quote": "Plan A covers Region B", "passage": 4, "confidence": "high"}


def test_clean_accept_has_no_flags():
    assert quote_flags(V, P, (0, 10), A, B, "covers", False) == []


@pytest.mark.parametrize("verdict,passage,window,type,merged,flag", [
    ({**V, "quote": "invented words"}, P, (0, 10), "covers", False, "quote is not in"),
    (V, P, (5, 10), "covers", False, "outside the provenance window"),
    (V, {"position": 4, "text": "Plan A covers Region B"}, (0, 10), "covers", False, None),
    ({**V, "confidence": "low"}, P, (0, 10), "covers", False, "confidence is low"),
    (V, {"position": 4, "text": "Plan A | Region: Region B | Plan A covers Region B"}, (0, 10), "covers", False,
     "table row"),
    (V, P, (0, 10), "accepts-level", False, "accepts-level"),
    (V, P, (0, 10), "covers", True, "merged node"),
])
def test_doubtful_accepts_are_flagged(verdict, passage, window, type, merged, flag):
    flags = quote_flags(verdict, passage, window, A, B, type, merged)
    assert (flag is None and flags == []) or any(flag in f for f in flags)


def test_passage_naming_only_one_end_is_flagged():
    p = {"position": 4, "text": "Plan A covers it."}
    flags = quote_flags({**V, "quote": "Plan A covers it"}, p, (0, 10), A, B, "covers", False)
    assert flags == ["passage [4] does not name both nodes"]


def test_high_risk_alone_is_not_reviewed_when_the_critic_is_sure():
    row = {"position": 4, "text": "Plan A | Region: Region B | Plan A covers Region B"}
    assert quote_flags(V, row, (0, 10), A, B, "has-level", True, review_high_risk=False) == []
    unsure = quote_flags({**V, "confidence": "medium"}, row, (0, 10), A, B, "has-level", True, review_high_risk=False)
    assert unsure and unsure[0].startswith("high-risk relation")


def test_evidence_doubts_are_reviewed_even_when_high_risk_review_is_off():
    flags = quote_flags({**V, "quote": "invented"}, P, (0, 10), A, B, "has-level", True, review_high_risk=False)
    assert any("quote is not in" in f for f in flags)


def test_a_node_named_by_the_documents_own_abbreviation_is_mentioned():
    office = {"name": "Quality Office", "aliases": []}
    terms = {"P.QO": "Quality Office", "XYZ": "Something Else"}
    assert mentions("The P.QO checks every report.", office, terms)
    assert not mentions("The P.QO checks every report.", office)  # without the document's definitions
    assert not mentions("The XYZ checks every report.", office, terms)  # an abbreviation of another name
    assert not mentions("The P.QOX checks it.", office, terms)  # a whole token only


def test_the_abbreviation_clears_the_does_not_name_both_flag():
    office = {"name": "Quality Office", "aliases": []}
    row = {"position": 4, "text": "The P.QO approves Plan A."}
    verdict = {"verdict": "accept", "quote": "The P.QO approves Plan A", "passage": 4, "confidence": "high"}
    assert any("does not name both" in f for f in quote_flags(verdict, row, (0, 10), office, A, "approves", False))
    assert quote_flags(verdict, row, (0, 10), office, A, "approves", False, terms={"P.QO": "Quality Office"}) == []


def test_a_defined_abbreviation_inside_the_node_name_counts_as_naming_it():
    plan = {"name": "Grant GP", "aliases": []}
    assert mentions("GP is reviewed each term.", plan, {"GP": "Grant Plan"})
    assert not mentions("GP is reviewed each term.", plan, {})  # only an abbreviation the document defines


def test_a_sure_accept_is_not_reviewed_only_because_the_passage_does_not_name_both_nodes():
    office = {"name": "Quality Office", "aliases": []}
    row = {"position": 4, "text": "It approves Plan A."}
    sure = {"verdict": "accept", "quote": "It approves Plan A", "passage": 4, "confidence": "high"}
    assert quote_flags(sure, row, (0, 10), office, A, "approves", False, False, review_unnamed=False) == []
    unsure = {**sure, "confidence": "medium"}
    assert any("does not name both" in f for f in
               quote_flags(unsure, row, (0, 10), office, A, "approves", False, False, review_unnamed=False))
    bad_quote = {**sure, "quote": "invented"}  # another doubt keeps the naming flag too
    assert len(quote_flags(bad_quote, row, (0, 10), office, A, "approves", False, False, review_unnamed=False)) == 2
