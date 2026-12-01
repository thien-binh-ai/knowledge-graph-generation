"""Checks on a relation that need no LLM and hold for any document (phase 2 before the critic, phase 4 after it).

Nodes are dicts with name, aliases; a passage is a dict with position, text. Links are the relations already
proposed or committed around the edge: (source keys, type, target keys), where keys are the ids an end is known by
(node id, draft id), so a draft and the node it was committed as match.
"""

import re
import unicodedata

NO_RELATION = {"", "none", "no relation", "withdrawn", "n/a", "null", "unrelated"}
# Types read as "source contains / classifies target": the reverse edge of the same type contradicts it, and a
# path of them through an intermediate node (a table, list or set) makes a direct edge a shortcut.
HIERARCHY = {"part-of", "instance-of", "has-level", "has-type"}
HIGH_RISK_TYPES = {"accepts-level", "has-level"}
TABLE_ROW = " | "  # how intake writes a table row (intake/infrastructure/tables.py)

Link = tuple[frozenset, str, frozenset]


def normalize(text: str) -> str:
    """Lower case, no accents, one space: OCR and copy differences do not hide a quote."""
    s = unicodedata.normalize("NFD", str(text).lower().replace("đ", "d"))
    s = "".join(c for c in s if unicodedata.category(c) != "Mn")
    return " ".join(re.sub(r"[;|]", " ", s).split())


def contains(passage: str, quote: str) -> bool:
    q = normalize(quote)
    return bool(q) and q in normalize(passage)


def names(node: dict) -> list[str]:
    """How a passage may refer to the node: its name, the name without its (qualifier), the qualifier when it
    is an abbreviation, and its aliases."""
    name = str(node.get("name", ""))
    out = [name, re.sub(r"\([^)]*\)", " ", name), *map(str, node.get("aliases") or [])]
    out += [q for q in re.findall(r"\(([^)]*)\)", name) if q.isupper() or "." in q]
    return [n for n in (normalize(x) for x in out) if len(n) >= 2]


def mentions(passage: str, node: dict, terms: dict[str, str] | None = None) -> bool:
    """The passage names the node: by its name, alias or qualifier, or by an abbreviation the document itself
    defines for one of those names (terms: {abbr: expansion}, read from the document's own passages)."""
    text = normalize(passage)
    known = names(node)
    if any(n in text for n in known):
        return True
    words = set(re.findall(r"\S+", str(node.get("name", ""))))
    # an abbreviation the document defines names the node when its expansion is one of the node's names, or when
    # the abbreviation is a word of the node's own name ("Học bổng HBHT" is named by "HBHT")
    return any(re.search(r"(?<![\w.\-])" + re.escape(normalize(abbr)) + r"(?![\w\-])", text)
               for abbr, full in (terms or {}).items() if normalize(full) in known or abbr in words)


def structural_problem(type: str, source: dict, target: dict, quote: str, passage: dict | None,
                       ends: tuple[frozenset, frozenset], links: list[Link]) -> tuple[str, bool] | None:
    """(reason, fixable) for a relation that cannot stand as proposed, or None. Not fixable means a new type would
    not help: the edge is dropped instead of sent back to the generator."""
    src, tgt = ends
    if src & tgt:
        return "self-loop: both ends are the same node", False
    if type.strip().lower() in NO_RELATION:
        return "no relation type", True
    if not str(quote).strip() or passage is None:
        return "the relation needs a quote and the passage it is copied from", True
    if not contains(passage["text"], quote):
        return f"the quote is not in passage [{passage['position']}]", True
    if type in HIERARCHY and any(s & tgt and t == type and g & src for s, t, g in links):
        return f"direction: the reverse edge {type} already exists", True
    if type == "has-type":
        general, kind = names(source)[:2], names(target)[:2]
        if any(k and k != g and k in g for k in kind for g in general):
            return "direction: has-type goes from the general concept to the kind named with it", True
    if type in HIERARCHY:
        middles = [g for s, _, g in links if s & src and not g & tgt]
        if any(m & s and t == type and g & tgt for m in middles for s, t, g in links):
            return f"shortcut: an intermediate node already links them with {type}", False
    return None


def quote_flags(verdict: dict, passage: dict | None, window: tuple[int, int], source: dict, target: dict,
                type: str, merged: bool, review_high_risk: bool = True, terms: dict[str, str] | None = None,
                review_unnamed: bool = True) -> list[str]:
    """Why a critic's accept still needs a review (phase 4); empty when it can be committed.

    review_high_risk=False: the high-risk group (table row, level types, merged node) is reviewed only when the
    critic was not sure (confidence below high). Its evidence checks above still apply in full.
    review_unnamed=False: a passage that does not name both nodes is reviewed only when the critic was not sure;
    a sure accept on a quote found in its passage inside the window is taken (a node is often named in the
    heading or row label one passage before, which the passage itself does not repeat)."""
    if passage is None:
        return ["the critic cited no passage"]
    flags = []
    if not contains(passage["text"], verdict.get("quote", "")):
        flags.append(f"the critic's quote is not in passage [{passage['position']}]")
    if not window[0] <= passage["position"] <= window[1]:
        flags.append(f"passage [{passage['position']}] is outside the provenance window {list(window)}")
    if not (mentions(passage["text"], source, terms) and mentions(passage["text"], target, terms)) and \
            (review_unnamed or verdict.get("confidence") != "high" or flags):
        flags.append(f"passage [{passage['position']}] does not name both nodes")
    if verdict.get("confidence") == "low":
        flags.append("the critic's confidence is low")
    risky = TABLE_ROW in passage["text"] or type in HIGH_RISK_TYPES or merged
    if risky and (review_high_risk or verdict.get("confidence") != "high"):
        flags.append("high-risk relation: " + ", ".join(
            w for w, on in (("table row", TABLE_ROW in passage["text"]), (type, type in HIGH_RISK_TYPES),
                            ("merged node", merged)) if on))
    return flags
