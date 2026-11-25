from sqlalchemy import Connection, text

from kg.mapping.domain.mapping_request import MappingRequest
from kg.shared import persist
from kg.shared.uow import UnitOfWork


class SqlMappingRequestRepository:
    def __init__(self, conn: Connection):
        self._conn = conn

    def get(self, id):
        r = self._conn.execute(text("select * from mapping_requests where id = :id"), {"id": id}).first()
        if r is None:
            return None
        return MappingRequest(str(r.id), r.data["input"], r.state, r.data["signals"], r.data["candidates"], r.version)

    def save(self, r):
        persist.save(self._conn, "mapping_requests", r, {
            "state": r.state, "data": {"input": r.input, "signals": r.signals, "candidates": r.candidates},
        })


class SqlMappingUnitOfWork(UnitOfWork):
    def _bind(self, conn: Connection) -> None:
        self.requests = SqlMappingRequestRepository(conn)
