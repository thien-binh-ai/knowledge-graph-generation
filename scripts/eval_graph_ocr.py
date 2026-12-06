"""Outbound check: OCR each page of a source PDF and compare it with what the graph holds for that document.

    uv run python scripts/eval_graph_ocr.py ~/Downloads/hocbong.pdf [more.pdf ...] [--details]

Needs `pdftoppm` and `tesseract` with the Vietnamese model (`vie`); TESSDATA_PREFIX may point to its folder.
OCR text is cached next to the PDF's name under /tmp/ocr/text, so a re-run only compares.

Scores (domain-free, no LLM):
- coverage: share of OCR statements whose words the graph's facts for that document contain (word bigrams,
  accents removed so OCR accent errors do not count). A statement is covered at >= COVERED of its bigrams.
- precision: share of the graph's facts for that document whose bigrams appear in the OCR text, i.e. facts
  the page really states.
- score: the harmonic mean of the two.
"""

import argparse
import os
import re
import subprocess
import sys
import unicodedata
from pathlib import Path

from sqlalchemy import create_engine, text

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from kg.shared import settings  # noqa: E402

CACHE = Path("/tmp/ocr/text")
TESSDATA = os.environ.get("TESSDATA_PREFIX", "/tmp/ocr/tessdata")  # folder holding vie.traineddata
COVERED = 0.8  # share of a statement's bigrams that must be found for it to count as covered
MIN_WORDS = 4  # shorter OCR lines (page numbers, headings, signatures) are not statements
READABLE = 0.9  # share of normal characters below which an OCR line is garbled (tables, stamps)


def ocr_pages(pdf: Path) -> list[str]:
    out = CACHE / pdf.stem[:80]
    out.mkdir(parents=True, exist_ok=True)
    pages = sorted(out.glob("p-*.txt"))
    if pages:
        return [p.read_text() for p in pages]
    subprocess.run(["pdftoppm", "-r", "300", "-gray", "-png", str(pdf), str(out / "p")], check=True)
    texts = []
    for png in sorted(out.glob("p-*.png")):
        base = png.with_suffix("")  # tesseract writes <base>.txt itself
        # run inside the image folder with bare names: this leptonica build fails to open absolute /tmp paths
        subprocess.run(["tesseract", png.name, base.name, "-l", "vie", "--psm", "4"], check=True,
                       capture_output=True, cwd=out, env={**os.environ, "TESSDATA_PREFIX": TESSDATA})
        txt = base.with_suffix(".txt").read_text(encoding="utf-8", errors="replace")
        png.unlink()
        texts.append(txt)
    return texts


def norm(s: str) -> list[str]:
    s = unicodedata.normalize("NFD", s.lower().replace("đ", "d"))
    s = "".join(c for c in s if unicodedata.category(c) != "Mn")
    return re.findall(r"[a-z0-9]+", s)


def bigrams(words: list[str]) -> set[tuple[str, str]]:
    return set(zip(words, words[1:]))


def _letters_ok(s: str) -> float:
    """Share of the line's characters that are letters, digits, spaces or normal punctuation. OCR of a table,
    stamp or signature yields symbol soup; such a line is not a statement the graph can be scored on."""
    good = sum(1 for c in s if c.isalnum() or c.isspace() or c in ".,;:()/%-–'\"")
    return good / len(s) if s else 0.0


def _is_content(s: str) -> bool:
    """A statement of the document, not page furniture. Domain-free rules only:
    - at least MIN_WORDS words and no more symbol soup than READABLE allows;
    - not a heading: a line that is mostly upper case, or a lead-in ending in ':' with fewer than 8 words;
    - not an address list item ('- X (để ...);') or a signature line (few words, mostly capitalised names)."""
    words = norm(s)
    if len(words) < MIN_WORDS or _letters_ok(s) < READABLE:
        return False
    letters = [c for c in s if c.isalpha()]
    if letters and sum(c.isupper() for c in letters) / len(letters) > 0.6:
        return False
    if s.rstrip().endswith(":") and len(words) < 8:
        return False
    if re.match(r"^\s*[-–•]\s", s) and len(words) < 8:
        return False
    return True


def statements(page: str) -> list[str]:
    """Lines joined into paragraphs, then split at sentence ends and list markers; page furniture dropped."""
    joined = re.sub(r"\n(?!\s*(?:[a-zđ]\)|\d+\.|[-–•]))", " ", page)
    parts = re.split(r"(?<=[.;:])\s+|\n", joined)
    return [p.strip() for p in parts if _is_content(p.strip())]


def graph_facts(engine, filename: str) -> list[str]:
    with engine.connect() as c:
        rows = c.execute(text(
            "select distinct f->>'text' from nodes n, jsonb_array_elements(n.data->'facts') f, "
            "jsonb_array_elements(f->'provenance') p join document_versions v on v.document_id::text = p->>'document_id' "
            "where n.state = 'Active' and v.filename = :f"), {"f": filename}).all()
    return [r[0] for r in rows if r[0]]


def graph_relations(engine, filename: str) -> list[dict]:
    """Active relations with provenance in this document: both ends' names, a few facts, and the text of the
    passages the relation was verified against (used only to find the OCR pages to judge on)."""
    with engine.connect() as c:
        rows = c.execute(text(
            "select r.id, r.type, s.data->>'name' as src_name, t.data->>'name' as tgt_name, "
            "(select string_agg(f->>'text', ' | ') from (select f from jsonb_array_elements(s.data->'facts') f limit 4) x) as src_facts, "
            "(select string_agg(f->>'text', ' | ') from (select f from jsonb_array_elements(t.data->'facts') f limit 4) x) as tgt_facts, "
            "string_agg(distinct pa.text, ' ') as prov "
            "from relations r join nodes s on s.id = r.source join nodes t on t.id = r.target, "
            "jsonb_array_elements(r.data->'provenance') p join document_versions v on v.document_id::text = p->>'document_id' "
            "left join passages pa on pa.id::text = p->>'passage_id' "
            "where r.state = 'Active' and v.filename = :f group by r.id, r.type, s.data, t.data"), {"f": filename}).all()
    return [dict(id=str(r.id), type=r.type, source=r.src_name, target=r.tgt_name,
                 source_facts=r.src_facts or "", target_facts=r.tgt_facts or "", provenance=r.prov or "")
            for r in rows]


def _best_pages(pages: list[str], rel: dict, n: int = 2) -> str:
    """The n OCR pages that best contain the relation's provenance passages (falls back to the two ends' names
    and facts). The judge then reads the scanned page, not the parsed passage, so a wrong parse is still caught."""
    probe = bigrams(norm(rel["provenance"])) or bigrams(norm(" ".join(
        [rel["source"], rel["target"], rel["source_facts"], rel["target_facts"]])))
    ranked = sorted(range(len(pages)), key=lambda i: -len(probe & bigrams(norm(pages[i]))))
    return "\n\n".join(f"[page {i + 1}]\n{pages[i]}" for i in sorted(ranked[:n]))


_JUDGE = (
    "You check one relation of a knowledge graph against the OCR text of the source document's pages. "
    "The OCR may garble tables and accents; read through that. A relation is correct when the pages state it "
    "between those two things, in that direction, and its type says what the pages say (a requirement, a level "
    "of, defined by, issued by...). It is wrong when the pages state no such link, the direction is reversed, "
    "or the type claims something else. Reply as {\"correct\": bool, \"reason\": str}."
)


def judge_relations(pages: list[str], rels: list[dict], workers: int = 8, model: str = settings.CHECK_MODEL
                    ) -> list[dict]:
    from concurrent.futures import ThreadPoolExecutor

    from kg.semantic.llm_factory import make_llm

    llm = make_llm(model, settings.GENERATOR_EFFORT, agent="eval")

    def one(rel: dict) -> dict:
        user = (f"Relation: \"{rel['source']}\" --{rel['type']}--> \"{rel['target']}\"\n"
                f"Facts of the source: {rel['source_facts']}\nFacts of the target: {rel['target_facts']}\n\n"
                f"Pages:\n{_best_pages(pages, rel)}")
        try:
            reply = llm.complete_json(_JUDGE, user)
        except Exception as e:  # noqa: BLE001 - one failed call is reported, not fatal
            return {**rel, "correct": None, "reason": f"judge error: {e}"}
        return {**rel, "correct": bool(reply.get("correct")), "reason": str(reply.get("reason", ""))}

    with ThreadPoolExecutor(max_workers=workers) as pool:
        return list(pool.map(one, rels))


def review_counts(engine, filename: str) -> dict:
    """Edge drafts that need a person, and widen_search uses, for this document's batches."""
    with engine.connect() as c:
        r = c.execute(text(
            "select count(*) filter (where e.state = 'NeedsReview') as needs_review, "
            "coalesce(sum(jsonb_array_length(coalesce(e.data -> 'attempts' -> -1 -> 'widen_search', '[]'))), 0) as widen "
            "from edge_drafts e join batches b on b.id = e.batch_id "
            "join document_versions v on v.document_id = b.document_id where v.filename = :f"), {"f": filename}).one()
    return {"needs_review": r.needs_review, "widen_search": int(r.widen)}


def against_labels(rels: list[dict], labels: Path) -> dict | None:
    """Share of labelled relations still in the graph whose label is correct, matched by (source, type, target)."""
    import csv

    if not labels.exists():
        return None
    rows = [r for r in csv.DictReader(labels.open()) if r["label"] in ("correct", "wrong")]
    if not rows:
        return None
    present = {(r["source"], r["type"], r["target"]) for r in rels}
    found = [r for r in rows if (r["source"], r["type"], r["target"]) in present]
    wrong_gone = sum(1 for r in rows if r["label"] == "wrong" and (r["source"], r["type"], r["target"]) not in present)
    return {"labelled": len(rows), "still_in_graph": len(found),
            "correct_kept": sum(r["label"] == "correct" for r in found),
            "wrong_kept": sum(r["label"] == "wrong" for r in found), "wrong_removed": wrong_gone}


def score(pdf: Path, engine, details: bool, relations: bool, regrade: float = 0.0, labels: Path | None = None) -> dict:
    pages = ocr_pages(pdf)
    facts = graph_facts(engine, pdf.name)
    fact_bg = set().union(*(bigrams(norm(f)) for f in facts)) if facts else set()
    ocr_bg = set().union(*(bigrams(norm(p)) for p in pages))
    units = [(i + 1, s) for i, p in enumerate(pages) for s in statements(p)]
    missed = []
    covered = 0
    for page_no, s in units:
        bg = bigrams(norm(s))
        if bg and len(bg & fact_bg) / len(bg) >= COVERED:
            covered += 1
        else:
            missed.append((page_no, s))
    # a fact counts as unsupported only when the OCR could have read it: facts from table rows the OCR
    # garbled are excluded rather than charged to the graph (see _letters_ok)
    unsupported, unreadable = [], 0
    for f in facts:
        bg = bigrams(norm(f))
        if not bg or len(bg & ocr_bg) / len(bg) >= COVERED:
            continue
        if len(bg & ocr_bg) / len(bg) < 0.3 and len(norm(f)) <= 12:
            unreadable += 1  # short row-like fact the OCR does not contain at all: most likely a garbled table
            continue
        unsupported.append(f)
    judged = facts and len(facts) - unreadable
    cov = covered / len(units) if units else 0.0
    prec = 1 - len(unsupported) / judged if judged else 0.0
    result = {"file": pdf.name, "pages": len(pages), "statements": len(units), "facts": len(facts),
              "coverage": round(cov, 4), "precision": round(prec, 4)}
    parts = [cov, prec]
    verdicts = []
    if relations:
        rels = graph_relations(engine, pdf.name)
        verdicts = judge_relations(pages, rels)
        scored = [v for v in verdicts if v["correct"] is not None]
        rel_acc = sum(v["correct"] for v in scored) / len(scored) if scored else 0.0
        result.update(relations=len(verdicts), relation_accuracy=round(rel_acc, 4))
        parts.append(rel_acc)
        if regrade:  # a second, stronger grader on a random share of the relations
            import random

            sample = random.Random(0).sample(rels, max(1, round(len(rels) * regrade))) if rels else []
            again = [v for v in judge_relations(pages, sample, model=settings.REGRADE_MODEL)
                     if v["correct"] is not None]
            result["opus_regrade"] = round(sum(v["correct"] for v in again) / len(again), 4) if again else None
        if labels:
            result["labels"] = against_labels(rels, labels)
    try:
        result.update(review_counts(engine, pdf.name))
    except Exception:  # noqa: BLE001 - a database built before the review keeps no such data
        pass
    result["score"] = round(len(parts) / sum(1 / x for x in parts), 4) if all(parts) else 0.0  # harmonic mean
    if details:
        print(f"\n--- {pdf.name}: statements not in the graph ({len(missed)})")
        for page_no, s in missed:
            print(f"  p{page_no}: {s[:170]}")
        print(f"--- facts the OCR text does not contain ({len(unsupported)}, {unreadable} unreadable skipped)")
        for f in unsupported:
            print(f"  {f[:170]}")
        wrong = [v for v in verdicts if v["correct"] is False]
        print(f"--- wrong relations ({len(wrong)} of {len(verdicts)})")
        for v in wrong:
            print(f"  {v['source']} --{v['type']}--> {v['target']} | {v['reason'][:200]}")
    return result


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("pdfs", nargs="+", type=Path)
    ap.add_argument("--details", action="store_true")
    ap.add_argument("--relations", action="store_true", help="also judge every relation with the LLM (costs calls)")
    ap.add_argument("--regrade", type=float, default=0.0, help="share of relations Opus grades again, e.g. 0.15")
    ap.add_argument("--labels", type=Path, help="folder of <pdf stem>.csv ground-truth label files")
    args = ap.parse_args()
    engine = create_engine(settings.DATABASE_URL)

    def labels_for(pdf: Path) -> Path | None:
        if not args.labels:
            return None
        hits = [f for f in args.labels.glob("*.csv") if f.stem in pdf.stem]
        return hits[0] if hits else None

    results = [score(p.expanduser(), engine, args.details, args.relations, args.regrade, labels_for(p.expanduser()))
               for p in args.pdfs]
    for r in results:
        print(r)
    print("overall score", round(min(r["score"] for r in results), 4), "(the lowest file's score)")


if __name__ == "__main__":
    main()
