from uuid import UUID

from fastapi import APIRouter, Request
from pydantic import BaseModel

from kg.mapping.application.map_input import receive_input
from kg.mapping.infrastructure.sql_repository import SqlMappingUnitOfWork
from kg.shared.errors import NotFound

router = APIRouter(prefix="/map")


class MapBody(BaseModel):
    text: str


@router.post("", status_code=202)
def post_map(body: MapBody, request: Request) -> dict:
    """C19. The worker resolves the request (it holds the models, D7); poll GET /map/{id}."""
    r = receive_input(SqlMappingUnitOfWork(request.app.state.engine), body.text)
    return {"id": r.id, "state": r.state}


@router.get("/{request_id}")
def get_map(request_id: UUID, request: Request) -> dict:
    with SqlMappingUnitOfWork(request.app.state.engine) as uow:
        r = uow.requests.get(str(request_id))
    if r is None:
        raise NotFound("request not found")
    return {"id": r.id, "state": r.state, "input": r.input, "signals": r.signals, "candidates": r.candidates}
