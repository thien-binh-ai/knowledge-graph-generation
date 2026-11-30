"""A document's own abbreviation definitions, read from its passages."""

from kg.shared.abbreviations import defined, glossary, inline, used


def test_a_glossary_run_is_read_as_pairs():
    text = "Article 3: List of abbreviations ABC Alpha Beta Council XYZ Xenon Yard Zone P.QA Quality Office"
    assert glossary(text) == {"ABC": "Alpha Beta Council", "XYZ": "Xenon Yard Zone", "P.QA": "Quality Office"}


def test_prose_with_one_or_two_abbreviations_is_not_a_glossary():
    assert glossary("The ABC meets twice a year and reports to the XYZ.") == {}


def test_capital_headings_are_not_taken_as_definitions():
    assert glossary("NATIONAL UNIVERSITY OF THE CITY ABC Alpha Beta Council XYZ Xenon Yard Zone QA Quality Assurance") \
        == {"ABC": "Alpha Beta Council", "XYZ": "Xenon Yard Zone", "QA": "Quality Assurance"}


def test_an_inline_definition_needs_matching_initials():
    assert inline("Students follow the learning outcome standard (LOS) of each plan.") == \
        {"LOS": "learning outcome standard"}
    assert inline("This applies to everyone (LOS).") == {}


def test_defined_merges_both_forms_and_used_keeps_those_that_occur():
    table = defined(["The quality office (QO) checks it.", "ABC Alpha Beta Council XYZ Xenon Yard Zone QA Quality Area"])
    assert table == {"QO": "quality office", "ABC": "Alpha Beta Council", "XYZ": "Xenon Yard Zone", "QA": "Quality Area"}
    assert used(["The ABC grants it.", "Ask the QA."], table) == {"ABC": "Alpha Beta Council", "QA": "Quality Area"}
    assert used(["The ABCD grants it."], table) == {}  # a whole token only
