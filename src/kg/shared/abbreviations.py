"""Abbreviations a document defines for itself, read from its own passages, so the merge judge can tell an
abbreviation that names the same thing from one that names something else (no list of known abbreviations).

Two forms are read, both common in regulations and specifications:
- a glossary run: "ABBR Its full words ABBR2 Its full words ..." (a list of abbreviations, flattened to one line);
- an inline definition: "full words (ABBR)".
"""

import re

_TOKEN = r"[A-ZĐ][A-ZĐ0-9]*(?:[.\-][A-ZĐ0-9]+)*"  # an all-capital token, possibly with "." or "-" (P.CTSV, X-Y)


def _is_abbr(token: str) -> bool:
    letters = [c for c in token if c.isalpha()]
    return len(letters) >= 2 and all(c.isupper() for c in letters)


def glossary(text: str) -> dict[str, str]:
    """{abbreviation: expansion} from a run of "ABBR words ABBR words ...". A run counts as a glossary only with
    at least three such pairs, so ordinary prose that contains an abbreviation is not read as one."""
    words = text.split()
    pairs, i = {}, 0
    while i < len(words):
        if _is_abbr(words[i]) and re.fullmatch(_TOKEN, words[i]):
            j = i + 1
            while j < len(words) and not (_is_abbr(words[j]) and re.fullmatch(_TOKEN, words[j])):
                j += 1
            expansion = " ".join(words[i + 1:j]).strip(" .;:,")
            # an expansion is written in normal case: a run of capitals is a heading, not a definition
            if 1 <= len(expansion.split()) <= 12 and not _is_abbr(expansion.replace(" ", "")):
                pairs[words[i]] = expansion
            i = j
        else:
            i += 1
    return pairs if len(pairs) >= 3 else {}


def inline(text: str) -> dict[str, str]:
    """{abbreviation: expansion} from "full words (ABBR)": the expansion is the words before the brackets whose
    initials spell the abbreviation's letters, so only a real definition is taken."""
    found = {}
    for m in re.finditer(r"\((" + _TOKEN + r")\)", text):
        abbr = m.group(1)
        if not _is_abbr(abbr):
            continue
        letters = [c for c in abbr if c.isalpha()]
        before = re.findall(r"[^\s()]+", text[:m.start()])
        for n in range(len(letters), min(len(before), 3 * len(letters)) + 1):
            words = before[-n:]
            if [w[0].upper() for w in words if w[0].isalpha()][:len(letters)] == letters and words[0][0].isalpha():
                found[abbr] = " ".join(words)
                break
    return found


def defined(passages: list[str]) -> dict[str, str]:
    """Every abbreviation the passages define, glossary entries first."""
    out: dict[str, str] = {}
    for p in passages:
        for k, v in inline(p).items():
            out.setdefault(k, v)
    for p in passages:
        out.update(glossary(p))
    return out


def used(texts: list[str], table: dict[str, str]) -> dict[str, str]:
    """The entries of `table` that occur, as whole tokens, in `texts`."""
    joined = " ".join(texts)
    return {k: v for k, v in table.items() if re.search(r"(?<![\w.\-])" + re.escape(k) + r"(?![\w\-])", joined)}
