"""Compare a fresh build with a reference build of the same documents: did a speed change alter the graph?

    uv run python scripts/build_check.py <new database> <reference database> [<second reference>]

Database names are on the local server (postgresql+psycopg://kg:kg@localhost:5433/<name>). The graph changes
only through what the LLMs decide, which varies from build to build, so the new build passes when it stays within
the spread of the reference builds (widened by half, at least 5%): node and relation counts, the share of edges
accepted, and OCR-eval coverage and precision of each document (no drop beyond the references' own spread plus one
point). Prints one line per measure and exits 0 only when all hold. It names no document: the documents are the ones
each database holds.
"""

import sys
from pathlib import Path

from sqlalchemy import create_engine, text

sys.path.insert(0, str(Path(__file__).parent))
import eval_graph_ocr as ev  # noqa: E402

BASE = "postgresql+psycopg://kg:kg@localhost:5433/"


def measures(db: str, pdfs: list[Path]) -> dict:
    e = create_engine(BASE + db)
    with e.connect() as c:
        q = lambda s: c.execute(text(s)).scalar()  # noqa: E731
        out = {"nodes": q("select count(*) from nodes where state = 'Active'"),
               "relations": q("select count(*) from relations where state = 'Active'"),
               "accepted_share": q("select count(*) filter (where state = 'Accepted') from edge_drafts")
               / max(q("select count(*) from edge_drafts"), 1)}
    for pdf in pdfs:
        r = ev.score(pdf, e, details=False, relations=False)
        out[f"coverage:{pdf.name[:16]}"], out[f"precision:{pdf.name[:16]}"] = r["coverage"], r["precision"]
    return out


def main() -> None:
    new, refs = sys.argv[1], sys.argv[2:]
    with create_engine(BASE + new).connect() as c:
        names = c.execute(text("select filename from document_versions")).scalars().all()
    pdfs = [p for n in names if (p := Path("~/Downloads").expanduser() / n).exists()]
    ref = [measures(r, pdfs) for r in refs]
    got = measures(new, pdfs)
    ok = True
    for k, v in got.items():
        lo, hi = min(r[k] for r in ref), max(r[k] for r in ref)
        if k.startswith(("coverage", "precision")):
            floor = lo - (hi - lo) - 0.01
            good, bound = v >= floor, f">= {floor:.4f}"
        else:
            slack = max((hi - lo) * 0.5, 0.05 * hi)
            good, bound = lo - slack <= v <= hi + slack, f"{lo - slack:.3f}..{hi + slack:.3f}"
        ok &= good
        print(f"{'ok  ' if good else 'FAIL'} {k:28} new={v:.4f}  ref={lo:.4f}..{hi:.4f}  allowed {bound}")
    print("GRAPH UNCHANGED (within build-to-build spread)" if ok else "GRAPH CHANGED")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
