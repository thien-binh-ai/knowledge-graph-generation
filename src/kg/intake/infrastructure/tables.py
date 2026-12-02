"""PDF tables → one line per row: "row label | column header: value | column header: value".

pypdf's plain text flattens a table into words that no longer say which value sits in which column. Its layout
mode keeps the columns as runs of spaces: a block of layout lines whose cells sit under the cells of a header
line is a table. Its rows replace, in the plain text, the lines that hold exactly the table's words; when no such
lines are found the plain text is kept as it is.

Merged cells: a cell left empty in a row is filled from the rows that have it. When the first data row has the
cell, the merge is top-aligned and the cell is carried down; otherwise the label sits in the middle of the rows it
covers and the nearest one is taken. A line that holds only a first-column cell is such a merged label, not a row.
"""

import re
from collections import Counter

_CELL = re.compile(r"\S+(?: {1,2}\S+)*")  # a cell: words separated by at most two spaces
MIN_COLUMNS = 3  # shortcut: 2-column blocks (abbreviation lists, letterheads) stay text; their header row cannot be told from a data row
MIN_ROWS = 2


def _cells(line: str) -> list[tuple[int, int, str]]:
    return [(m.start(), m.end(), m.group()) for m in _CELL.finditer(line)]


def _words(text: str) -> Counter:
    return Counter(re.findall(r"\w+", text.lower()))


def _column(cell: tuple[int, int, str], cols: list[list[int]]) -> int | None:
    """The column the cell lies in, or None when it crosses a column boundary (prose, not a cell). Columns are cut
    halfway between neighbouring header cells: data cells are often wider or offset from their header."""
    cuts = [(cols[c][1] + cols[c + 1][0]) / 2 for c in range(len(cols) - 1)]
    first = sum(cell[0] >= x for x in cuts)
    last = sum(cell[1] - 1 >= x for x in cuts)
    return first if first == last else None


def _fill(rows: list[tuple[int, dict]], labels: list[tuple[int, str]], c: int) -> None:
    """Fill column c of the rows that lack it (merged cells). rows: (line index, {column: text})."""
    anchors = [(i, r[c]) for i, r in rows if c in r] + (labels if c == 0 else [])
    if not anchors or not rows:
        return
    top_aligned = c in rows[0][1]
    for i, r in rows:
        if c in r:
            continue
        above = [a for a in anchors if a[0] < i]
        if top_aligned and above:
            r[c] = max(above)[1]
        else:  # nearest, ties to the one above
            r[c] = min(anchors, key=lambda a: (abs(a[0] - i), a[0] > i))[1]


def _table_at(lines: list[str], i: int) -> tuple[int, list[str], Counter] | None:
    """(index after the table, row lines, words of the lines it covers) for a table whose header is line i."""
    header = _cells(lines[i])
    if len(header) < MIN_COLUMNS:
        return None
    cols = [[s, e] for s, e, _ in header]
    names = [t for _, _, t in header]
    words = _words(lines[i])
    j = i + 1
    # a header cell wrapped onto the line(s) directly below it, each holding only header cells the header line has
    # and fewer cells than the header; a blank line ends the header
    while j < len(lines):
        cells = _cells(lines[j])
        placed = [_column(c, cols) for c in cells]
        if not cells or len(cells) >= len(cols) or None in placed:
            break
        for c, (s, e, t) in zip(placed, cells):
            names[c] += " " + t
            cols[c] = [min(cols[c][0], s), max(cols[c][1], e)]
        words += _words(lines[j])
        j += 1
    rows: list[tuple[int, dict]] = []
    labels: list[tuple[int, str]] = []
    end = j
    while j < len(lines):
        if not lines[j].strip():
            j += 1
            continue
        cells = _cells(lines[j])
        placed = [_column(c, cols) for c in cells]
        if None in placed or len(set(placed)) < len(placed):
            break  # a cell outside the columns, or two cells in one column: the table has ended
        row = {c: t for c, (_, _, t) in zip(placed, cells)}
        if set(row) == {0}:
            labels.append((j, row[0]))  # a merged first-column label on a line of its own
        elif len(row) >= 2:
            rows.append((j, row))
        else:
            break  # shortcut: one cell in a later column ends the table; a wrapped cell inside a row is not joined
        words += _words(lines[j])
        j += 1
        end = j
    if len(rows) < MIN_ROWS:
        return None
    for c in range(len(cols)):
        _fill(rows, labels, c)
    out = []
    for _, r in rows:
        parts = [r.get(0, "")] + [f"{names[c]}: {r[c]}" for c in range(1, len(cols)) if c in r]
        out.append(" | ".join(p for p in parts if p))
    return end, out, words


def tables(layout: str) -> list[tuple[list[str], Counter]]:
    """Every table in one page of layout-mode text: (row lines, words of the lines it covers)."""
    lines = layout.split("\n")
    found, i = [], 0
    while i < len(lines):
        t = _table_at(lines, i)
        if t:
            i, rows, words = t
            found.append((rows, words))
        else:
            i += 1
    return found


def rows_in_plain(plain: str, layout: str) -> str:
    """The page's plain text with each table's lines replaced by its rows, one per line."""
    lines = plain.split("\n")
    for rows, words in tables(layout):
        for i in range(len(lines)):
            if not _words(lines[i]):
                continue
            rem, j = words.copy(), i
            while j < len(lines) and sum(rem.values()) and _words(lines[j]) <= rem:
                rem -= _words(lines[j])
                j += 1
            if not sum(rem.values()):
                lines[i:j] = rows
                break
    return "\n".join(lines)
