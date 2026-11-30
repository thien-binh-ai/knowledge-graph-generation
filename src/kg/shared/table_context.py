"""The sentence that introduces a table, for a fact that is one of its rows.

A table row says nothing about what it classifies: "Level | Range: 80 to 90" reads the same in a course-grade
table and in a standing-by-average table. The sentence before the table does ("courses are graded as
follows:", "standing by the term average is as follows:"), so the merge judge gets it with each row fact.
Rows are passages that contain " | " (intake writes table rows that way); the lead-in is the nearest passage
before the first row of the table that is not a row and not a bare list number.
"""

import re

TABLE_ROW = " | "
TABLES = "\x00tables"  # key in the merge judge's `terms` for the table lead-ins (not an abbreviation)
_BARE_NUMBER = re.compile(r"^\s*(?:\d+|[a-zđ])[.)]?\s*$", re.IGNORECASE)


def lead_ins(passages: list[dict]) -> dict[str, str]:
    """{row passage id: the sentence introducing its table}, for every row passage that has one.
    passages: [{id, position, text}] of one document version, in any order."""
    ordered = sorted(passages, key=lambda p: p["position"])
    out: dict[str, str] = {}
    lead = None
    for i, p in enumerate(ordered):
        if TABLE_ROW not in p["text"]:
            continue
        previous = ordered[i - 1] if i else None
        if previous is None or TABLE_ROW not in previous["text"]:  # first row of a table: find its lead-in
            lead = None
            for q in reversed(ordered[:i]):
                if TABLE_ROW in q["text"] or _BARE_NUMBER.match(q["text"]):
                    continue
                lead = q["text"]
                break
        if lead:
            out[p["id"]] = lead
    return out
