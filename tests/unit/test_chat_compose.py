"""The chat message is the assistant's own words, laid out by the server; its facts are checked against what the
tools returned."""

from kg.api.chat import FALLBACK, Point, Reply, compose, language, layout

ACTIONS = [
    {"tool": "ask_graph", "result": {"state": "Mapped", "candidates": [{"name": "Plan A"}, {"name": "Plan B"}]}},
    {"tool": "get_node", "result": {"name": "Fee table", "facts": []}},
    {"tool": "get_neighbors", "result": [{"name": "Region C", "type": "covers"}]},
]
MESSAGE = "Yes, plan A covers region C. The fee is 10 a month."


def test_the_message_is_shown_as_written_and_node_names_stay_hidden():
    out = compose(Reply(message=MESSAGE, points=[Point(text="Plan A covers region C.", node="Plan A"),
                                                 Point(text="The fee is 10.", node="Fee table")]), ACTIONS)
    assert out["reply"] == MESSAGE and out["sources"] == ["Fee table", "Plan A"] and out["dropped_points"] == 0


def test_a_fact_from_a_node_no_tool_returned_withholds_the_reply():
    out = compose(Reply(message="Yes, plan Z is free.", points=[Point(text="Plan Z is free.", node="Plan Z")]),
                  ACTIONS, "Is plan Z free?")
    assert out == {"reply": FALLBACK["en"]["unsure"], "status": "unverified", "sources": [], "dropped_points": 1}


def test_not_found_keeps_the_assistants_own_kind_words():
    own = "I couldn't find anything about parking in the documents I have."
    out = compose(Reply(status="not_found", message=own), ACTIONS)
    assert out == {"reply": own, "status": "not_found", "sources": [], "dropped_points": 0}


def test_not_found_that_still_cites_near_nodes_gets_the_fallback_in_the_question_language():
    out = compose(Reply(status="not_found", message="The nearest is plan B.",
                        points=[Point(text="Plan B covers region C.", node="Plan B")]), ACTIONS, "Is there parking?")
    assert out == {"reply": FALLBACK["en"]["not_found"], "status": "not_found", "sources": [], "dropped_points": 1}
    vi = compose(Reply(status="not_found", message=" "), ACTIONS, "Có chỗ đậu xe không?")
    assert vi["reply"] == FALLBACK["vi"]["not_found"]


def test_language_is_detected_from_the_question():
    assert language("Is there parking?") == "en" and language("Có chỗ đậu xe không?") == "vi"


def test_three_or_more_details_become_a_list_and_steps_are_numbered():
    r = Reply(message="Plan A is the top plan.", details=["It needs a top score", "It pays 120% of the base.",
                                                         "It has at most 10% of the places."])
    assert layout(r) == ("Plan A is the top plan.\n- It needs a top score\n- It pays 120% of the base.\n"
                         "- It has at most 10% of the places.")
    r.steps = True
    assert layout(r).splitlines()[1:] == ["1. It needs a top score", "2. It pays 120% of the base.",
                                          "3. It has at most 10% of the places."]


def test_a_short_lead_line_always_introduces_its_details_as_a_list():
    r = Reply(status="needs_info", message="Plan B:", details=["It needs a high score", "It pays about 110%."],
              question="What is your score?")
    assert layout(r) == "Plan B:\n- It needs a high score\n- It pays about 110%.\n\nWhat is your score?"
    assert layout(Reply(message="Yes.")) == "Yes."


def test_a_long_answer_with_one_or_two_details_keeps_them_as_sentences():
    long = ("Yes, you get plan B, because your score is high and your rating is good enough for it this term, "
            "and nothing in your record rules it out.")
    assert len(long) > 120
    r = Reply(message=long, details=["It pays about 110% of the base"])
    assert layout(r) == long + " It pays about 110% of the base."


def test_details_that_repeat_the_answer_are_dropped_even_when_reworded():
    r = Reply(message="Plan A needs a top score and a top rating, and it is the best plan the scheme offers.",
              details=["The condition is a top score.", "The other condition is a top rating.",
                       "It has at most 10% of the places."])
    out = layout(r)
    assert "It has at most 10% of the places." in out
    assert "The condition is a top score" not in out and "The other condition" not in out


def test_a_question_is_shown_only_when_the_answer_waits_on_the_user():
    assert layout(Reply(message="Yes.", question="Anything else?")) == "Yes."
    assert layout(Reply(status="needs_info", message="It depends.", question="What is your score?")).endswith("score?")


def test_cited_node_names_match_despite_case_accents_or_qualifier():
    acts = [{"tool": "get_node", "result": {"name": "Plan Élite (yearly scheme)"}}]
    for cited in ("plan élite (yearly scheme)", "Plan Elite (yearly scheme)", "Plan Élite"):
        assert compose(Reply(message="Yes.", points=[Point(text="x", node=cited)]), acts)["status"] == "answered"


def test_vietnamese_typed_without_accents_is_vietnamese():
    for q in ("tai sao bi loi vay", "toi co duoc hoc bong khong", "diem ren luyen bao nhieu thi dat loai gioi"):
        assert language(q) == "vi", q
    for q in ("What is the scholarship condition?", "Can I get a scholarship with a GPA of 3.5?", "Is there parking?",
           "How many credits do I need to graduate?"):
        assert language(q) == "en", q


def test_reply_language_follows_the_latest_message():
    from kg.api.chat import reply_in
    assert "Vietnamese" in reply_in("Điều kiện xét học bổng là gì?")
    assert "English" in reply_in("What are the scholarship conditions?")
