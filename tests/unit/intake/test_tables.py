from kg.intake.infrastructure.parser import parse
from kg.intake.infrastructure.tables import rows_in_plain, tables

# A synthetic table as pypdf's layout mode gives it: a wrapped header, a first-column cell merged over three rows
# and printed in their middle, a second one merged over two rows and printed at the top, and a last column merged
# over the two rows of "Beta" (printed once, on its first row).
LAYOUT = """
   Pricing plans:

       Plan              Region          Seats          Monthly
       name                                             price

                         North           1 to 5         10
       Alpha             South           6 to 20        8
                         East            21 or more     6

       Beta              West            any            20
                         Central         any
   The prices include tax.
"""
PLAIN = """Pricing plans:
Plan
name Region Seats Monthly
price
North 1 to 5 10
Alpha South 6 to 20 8
East 21 or more 6
Beta West any 20
Central any
The prices include tax."""

ROWS = [
    "Alpha | Region: North | Seats: 1 to 5 | Monthly price: 10",
    "Alpha | Region: South | Seats: 6 to 20 | Monthly price: 8",
    "Alpha | Region: East | Seats: 21 or more | Monthly price: 6",
    "Beta | Region: West | Seats: any | Monthly price: 20",
    "Beta | Region: Central | Seats: any | Monthly price: 20",
]


def test_rows_carry_merged_cells():
    [(rows, _)] = tables(LAYOUT)
    assert rows == ROWS


def test_plain_text_lines_of_the_table_are_replaced():
    out = rows_in_plain(PLAIN, LAYOUT).split("\n")
    assert out == ["Pricing plans:", *ROWS, "The prices include tax."]


def test_prose_and_two_column_lists_are_not_tables():
    layout = "   Some text that wraps\n   onto a second line.\n\n   ABC        A long name\n   DEF        Another name\n"
    assert tables(layout) == []


def test_plain_text_kept_when_the_table_words_are_not_found():
    assert rows_in_plain("unrelated text", LAYOUT) == "unrelated text"


def test_each_row_is_one_passage():
    text = rows_in_plain(PLAIN, LAYOUT)
    passages = [p.text for p in parse("6f1c1d1e-0000-4000-8000-000000000000", text.encode())]
    assert passages == ["Pricing plans:", *ROWS, "The prices include tax."]
