"""Transactional outbox (D6): events are rows written with the state change; a worker delivers them at least once."""

import json
import logging
from collections.abc import Callable

from sqlalchemy import Connection, Engine, text

from kg.shared import settings
from kg.shared.errors import Rejected
from kg.shared.events import DomainEvent
from kg.shared.ids import new_id

log = logging.getLogger("kg.outbox")
Handler = Callable[[dict], None]

# Graph commits and their follow-ups: short DB work, no BERTScore. Delivered before the slow agent events,
# so an accepted or human-approved draft shows up in the graph in seconds, not after the whole backlog.
FAST_EVENTS = (
    "DocumentDeleted", "PassagesRemoved", "NodeRetired",
    "NodeDraftAccepted", "NodeDraftHumanApproved", "NodeDraftDiscarded", "EdgeDraftAccepted",
    "NodeCreated", "FactsAbsorbed", "NodeRevived", "NodesMerged",
)
# Then the steps that start a document, so a new upload is parsed and drafted without waiting for the
# verification backlog of earlier documents (its drafts then queue with everyone else's).
START_EVENTS = ("DocumentUploaded", "NewVersionUploaded", "DocumentParsed", "ChangedPassagesDetected", "BatchStarted")

_INSERT = text(
    "insert into outbox (id, name, payload, occurred_at) "
    "values (:id, :name, cast(:payload as jsonb), :occurred_at)"
)


def write(conn: Connection, events: list[DomainEvent]) -> None:
    """Store events in the caller's transaction (D2), so they exist only if the state change does."""
    for e in events:
        conn.execute(
            _INSERT,
            {"id": new_id(), "name": e.name, "payload": json.dumps(e.data, default=str), "occurred_at": e.occurred_at},
        )


def dispatch_once(engine: Engine, handlers: dict[str, list[Handler]], limit: int = 20) -> int:
    """Deliver up to `limit` due events; returns how many were taken.

    Each handler runs its own use case (own transaction). A Rejected handler means the command no
    longer applies (already done, state moved on): logged, not retried. Any other error retries the
    whole event with exponential backoff, so every handler must be idempotent (D6).
    """
    # Events no handler listens to (a record such as JudgeDecided or RelationLinked) are delivered at once, in
    # bulk and in their own short transaction: a lane used to take each of them in turn, and they were a third
    # of a build's events. Rows another lane holds are skipped (they are taken next time), so lanes never wait
    # on each other here: holding this update across a handler's LLM call stalled every lane behind it.
    with engine.begin() as conn:
        conn.execute(text(
            "update outbox set delivered_at = now() where id in (select id from outbox where delivered_at is null "
            "and not (name = any(:handled)) for update skip locked)"), {"handled": [n for n, h in handlers.items() if h]})
    with engine.begin() as conn:
        rows = conn.execute(
            text(
                "select id, name, payload, attempts from outbox "
                "where delivered_at is null and next_attempt_at <= now() "
                "order by case when name = 'MappingRequested' then 0 when name = any(:fast) then 1 "
                "when name = any(:start) then 2 else 3 end, id limit :n for update skip locked"
            ),
            {"n": limit, "fast": list(FAST_EVENTS), "start": list(START_EVENTS)},
        ).all()
        for row in rows:
            try:
                for handle in handlers.get(row.name, []):
                    try:
                        handle(row.payload)
                    except Rejected as e:
                        log.info("%s %s: %s skipped: %s", row.name, row.id, handle.__name__, e)
            except Exception as e:  # noqa: BLE001 - any failure is retried (A15)
                attempts = row.attempts + 1
                parked = attempts >= settings.OUTBOX_MAX_ATTEMPTS
                (log.error if parked else log.warning)("%s %s attempt %d failed: %r", row.name, row.id, attempts, e)
                conn.execute(
                    text(
                        "update outbox set attempts = :a, last_error = :err, "
                        "next_attempt_at = now() + make_interval(secs => least(power(2, :a), 300)), "
                        "delivered_at = case when :parked then now() end where id = :id"
                    ),
                    {"a": attempts, "err": repr(e), "parked": parked, "id": row.id},
                )
                continue
            conn.execute(text("update outbox set delivered_at = now() where id = :id"), {"id": row.id})
    return len(rows)


def drain(engine: Engine, handlers: dict[str, list[Handler]], max_rounds: int = 1000) -> None:
    """Deliver until nothing is due (tests and one-shot runs)."""
    for _ in range(max_rounds):
        if dispatch_once(engine, handlers) == 0:
            return
    raise RuntimeError("outbox did not drain")
