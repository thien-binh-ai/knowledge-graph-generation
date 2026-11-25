import json
from functools import partial

from psycopg.types.json import Jsonb
from sqlalchemy import Connection, text
from sqlalchemy.exc import IntegrityError

from kg.shared import outbox
from kg.shared.errors import Rejected, UniqueViolation

_dumps = partial(json.dumps, default=str)


def bind(value):
    return Jsonb(value, dumps=_dumps) if isinstance(value, (dict, list)) else value


def vector(v: list[float] | None) -> str | None:
    """pgvector accepts '[1,2,3]' text; avoids registering a custom type on every connection."""
    return None if v is None else "[" + ",".join(f"{x:.6f}" for x in v) + "]"


def parse_vector(s: str | None) -> list[float] | None:
    return None if s is None else json.loads(s)


def save(conn: Connection, table: str, agg, columns: dict) -> None:
    """Insert (agg.version == 0) or update with an optimistic lock (D4), then write agg.events to the outbox (D2)."""
    params = {"id": agg.id, "v": agg.version, **{k: bind(v) for k, v in columns.items()}}
    try:
        with conn.begin_nested():  # keeps the outer transaction usable after a unique violation
            if agg.version == 0:
                cols = ", ".join(["id", "version", *columns])
                vals = ", ".join([":id", "1", *(f":{c}" for c in columns)])
                conn.execute(text(f"insert into {table} ({cols}) values ({vals})"), params)
            else:
                sets = ", ".join([*(f"{c} = :{c}" for c in columns), "version = version + 1"])
                r = conn.execute(text(f"update {table} set {sets} where id = :id and version = :v"), params)
                if r.rowcount != 1:
                    raise Rejected("concurrent change")
    except IntegrityError as e:
        name = getattr(getattr(e.orig, "diag", None), "constraint_name", None)
        if name is None:
            raise
        raise UniqueViolation(name) from None
    agg.version += 1
    outbox.write(conn, agg.events)
    agg.events.clear()
