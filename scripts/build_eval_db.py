"""Build PDFs into a fresh database with the real agents, one-shot, and print the LLM calls, tokens and time.

    DATABASE_URL=postgresql+psycopg://kg:kg@localhost:5433/kg_eval_new uv run python scripts/build_eval_db.py a.pdf b.pdf

The database named in DATABASE_URL is dropped and recreated first: never point it at a database you keep.
"""

import json
import logging
import sys
import threading
import time
from collections import Counter
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from kg.shared import settings  # noqa: E402

KEEP = {"kg", "postgres", "template0", "template1"}


def fresh_database(url: str) -> None:
    name = make_url(url).database
    if name in KEEP or not name.startswith("kg_eval"):
        raise SystemExit(f"refusing to recreate database {name!r}: use a kg_eval_* name")
    admin = create_engine(make_url(url).set(database="postgres"), isolation_level="AUTOCOMMIT")
    with admin.connect() as c:
        c.execute(text(f'drop database if exists "{name}" with (force)'))
        c.execute(text(f'create database "{name}"'))
        c.execute(text(f'alter database "{name}" owner to current_user'))
    with create_engine(url).begin() as c:
        c.execute(text("create extension if not exists vector"))
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "alembic"))
    cfg.set_main_option("sqlalchemy.url", url)
    command.upgrade(cfg, "head")


USAGE: Counter = Counter()
_LOCK = threading.Lock()


def count_usage() -> None:
    """Count every Messages call and its tokens, per model (both the plain and the beta endpoint)."""
    import anthropic.resources.beta.messages.messages as beta
    import anthropic.resources.messages.messages as plain

    for mod in (plain, beta):
        create = mod.Messages.create

        def counted(self, *a, _create=create, **kw):
            r = _create(self, *a, **kw)
            u = getattr(r, "usage", None)
            with _LOCK:
                USAGE[f"{kw.get('model')}:calls"] += 1
                for k in ("input_tokens", "output_tokens", "cache_read_input_tokens", "cache_creation_input_tokens"):
                    USAGE[f"{kw.get('model')}:{k}"] += getattr(u, k, 0) or 0
            return r
        mod.Messages.create = counted


def run_until_idle(engine, table, lanes: int) -> None:
    """Deliver with several lanes, as the worker does, until no event is left undelivered (retries included)."""
    from kg.shared import outbox

    def pending() -> int:
        """Graph work still to do. The prompt revision a settled batch proposes (PromptRevisionProposed and its
        regression) re-drafts a sample to test the prompt, and changes no node or relation: not build time."""
        with engine.connect() as c:
            return c.execute(text(
                "select count(*) from outbox where delivered_at is null and name <> 'PromptRevisionProposed'"
            )).scalar() + c.execute(text("select count(*) from documents where state <> 'Built'")).scalar()

    stop = threading.Event()

    def lane():
        while not stop.is_set():
            if outbox.dispatch_once(engine, table) == 0:
                time.sleep(1)
    threads = [threading.Thread(target=lane, daemon=True) for _ in range(lanes)]
    for t in threads:
        t.start()
    while pending():
        time.sleep(5)
    stop.set()
    for t in threads:
        t.join()


def main() -> None:
    logging.basicConfig(level=logging.WARNING, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    pdfs = [Path(p).expanduser() for p in sys.argv[1:]]
    fresh_database(settings.DATABASE_URL)
    from kg.intake.application.upload_document import upload_document
    from kg.intake.infrastructure.sql_repository import SqlIntakeUnitOfWork
    from kg.worker import handlers, real_agents

    count_usage()
    lanes = settings.WORKER_CONCURRENCY
    engine = create_engine(settings.DATABASE_URL, pool_size=3 * lanes, max_overflow=lanes, pool_pre_ping=True)
    table = handlers(engine, real_agents())
    started = time.monotonic()  # all files at once, as when a user uploads them together
    for pdf in pdfs:
        upload_document(SqlIntakeUnitOfWork(engine), pdf.name, pdf.read_bytes())
    run_until_idle(engine, table, lanes)
    print(json.dumps({"files": [p.name for p in pdfs], "build_seconds": round(time.monotonic() - started),
                      "usage": dict(USAGE)}))
    with engine.connect() as c:
        parked = c.execute(text("select name, last_error from outbox where attempts >= :n"),
                           {"n": settings.OUTBOX_MAX_ATTEMPTS}).all()
        edges = c.execute(text("select state, count(*) from edge_drafts group by 1")).all()
    print("edge drafts:", dict(edges))
    for name, err in parked:
        print("parked:", name, (err or "")[:200])


if __name__ == "__main__":
    main()
