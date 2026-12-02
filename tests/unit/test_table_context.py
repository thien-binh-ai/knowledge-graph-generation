"""The sentence that introduces a table, attached to each of its rows."""

from kg.shared.table_context import lead_ins


def ps(*texts):
    return [{"id": f"p{i}", "position": i, "text": t} for i, t in enumerate(texts)]


def test_each_row_gets_the_sentence_before_its_table_skipping_list_numbers():
    passages = ps("Items are rated as follows:", "Top | Score: 90 to 100", "High | Score: 80 to 90",
                  "Other prose.", "4.", "Terms are ranked by their average:", "Top | Score: 90 to 100")
    assert lead_ins(passages) == {"p1": "Items are rated as follows:", "p2": "Items are rated as follows:",
                                  "p6": "Terms are ranked by their average:"}


def test_a_document_without_tables_has_no_lead_ins():
    assert lead_ins(ps("One sentence.", "Another sentence.")) == {}
