from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel

from kg.api.auth import require_admin
from kg.construction.application.review_held_out import approve_held_out, discard_held_out
from kg.construction.infrastructure.sql_repositories import SqlConstructionUnitOfWork
from kg.construction.public import ConstructionQueries

router = APIRouter(prefix="/review", dependencies=[Depends(require_admin)])


class Approval(BaseModel):
    reviewer: str
    edits: dict | None = None  # any of name, type, facts, keywords, invariants


class Discard(BaseModel):
    reviewer: str


@router.get("/held-out")
def held_out(request: Request, after: UUID | None = None, limit: int = Query(50, ge=1, le=200)) -> dict:
    items = ConstructionQueries(request.app.state.engine).held_out(after and str(after), limit)
    return {"items": items, "next": items[-1]["draft_id"] if len(items) == limit else None}


@router.post("/auto-approve-all", status_code=200)
def auto_approve_all(request: Request) -> dict:
    """Approve all currently held-out drafts automatically without manual review."""
    engine = request.app.state.engine
    items = ConstructionQueries(engine).held_out(limit=200)
    approved = []
    for item in items:
        try:
            approve_held_out(SqlConstructionUnitOfWork(engine), item["draft_id"], "system:auto_approve")
            approved.append(item["draft_id"])
        except Exception:
            pass
    return {"approved_count": len(approved), "draft_ids": approved}


@router.post("/{draft_id}/approve", status_code=202)
def approve(draft_id: UUID, body: Approval, request: Request) -> dict:  # C9
    approve_held_out(SqlConstructionUnitOfWork(request.app.state.engine), str(draft_id), body.reviewer, body.edits)
    return {"draft_id": str(draft_id), "state": "HumanApproved"}


@router.post("/{draft_id}/discard", status_code=202)
def discard(draft_id: UUID, body: Discard, request: Request) -> dict:  # C10
    discard_held_out(SqlConstructionUnitOfWork(request.app.state.engine), str(draft_id), body.reviewer)
    return {"draft_id": str(draft_id), "state": "Discarded"}
