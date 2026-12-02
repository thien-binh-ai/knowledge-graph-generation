"""Events no handler listens to are delivered at once, kept in the outbox, and never take a lane."""

from sqlalchemy import text

from kg.shared import outbox
from kg.shared.events import DomainEvent


def test_events_without_a_handler_are_delivered_in_bulk_and_kept(db):
    with db.begin() as conn:
        outbox.write(conn, [DomainEvent("RecordOnly", {"i": i}) for i in range(5)] + [DomainEvent("Work", {"i": 0})])
    done = []
    taken = outbox.dispatch_once(db, {"Work": [lambda p: done.append(p["i"])], "Unused": []}, limit=1)
    with db.connect() as conn:
        rows = conn.execute(text("select name, delivered_at is not null from outbox order by name")).all()
    assert taken == 1 and done == [0]  # the one lane-sized take went to the event that has work
    assert rows == [("RecordOnly", True)] * 5 + [("Work", True)]  # the records stay, marked delivered


def test_a_lane_busy_in_a_handler_does_not_stall_the_others(db):  # each lane's take must not wait on another's
    import threading
    with db.begin() as conn:
        outbox.write(conn, [DomainEvent("Slow", {}), DomainEvent("Fast", {}), DomainEvent("RecordOnly", {})])
    inside, release = threading.Event(), threading.Event()

    def slow(payload):  # stands in for an LLM call
        inside.set()
        release.wait(10)
    table = {"Slow": [slow], "Fast": [lambda p: None]}
    first = threading.Thread(target=outbox.dispatch_once, args=(db, table), kwargs={"limit": 1})
    first.start()
    assert inside.wait(5)
    with db.begin() as conn:  # a new record arrives while the first lane is still in its handler
        outbox.write(conn, [DomainEvent("RecordOnly", {"late": True})])
    second = threading.Thread(target=outbox.dispatch_once, args=(db, table), kwargs={"limit": 1})
    second.start()
    second.join(timeout=5)
    stalled = second.is_alive()
    release.set()
    first.join(timeout=5)
    second.join(timeout=5)
    assert not stalled

