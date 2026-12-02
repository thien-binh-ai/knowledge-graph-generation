from uuid import UUID

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from kg.mapping.application.map_input import receive_input
from kg.mapping.infrastructure.sql_repository import SqlMappingUnitOfWork
from kg.harness.skills import list_skills, split_command
from kg.shared.errors import NotFound

router = APIRouter(prefix="/map")


class MapBody(BaseModel):
    text: str


@router.get("/skills")
def get_skills() -> list[dict]:
    """Skills a user can invoke by starting the input with /name."""
    return list_skills("mapper")


@router.post("", status_code=202)
def post_map(body: MapBody, request: Request) -> dict:
    """C19. The worker resolves the request (it holds the models, D7); poll GET /map/{id}."""
    skill, rest = split_command(body.text)
    names = [s["name"] for s in list_skills("mapper")]
    if skill and skill not in names:
        raise HTTPException(422, f"unknown skill /{skill}; available: {', '.join('/' + n for n in names)}")
    if skill and not rest:
        raise HTTPException(422, f"/{skill} needs text after it")
    r = receive_input(SqlMappingUnitOfWork(request.app.state.engine), body.text)
    return {"id": r.id, "state": r.state}


@router.get("/{request_id}")
def get_map(request_id: UUID, request: Request) -> dict:
    with SqlMappingUnitOfWork(request.app.state.engine) as uow:
        r = uow.requests.get(str(request_id))
    if r is None:
        raise NotFound("request not found")
    return {"id": r.id, "state": r.state, "input": r.input, "signals": r.signals, "candidates": r.candidates}
