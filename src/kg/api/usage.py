"""Token meter for admins: LLM tokens and estimated cost over a recent window."""

from fastapi import APIRouter, Depends, Query, Request

from kg.api.auth import require_admin
from kg.shared import usage

router = APIRouter(prefix="/usage", dependencies=[Depends(require_admin)])


@router.get("")
def get_usage(request: Request, hours: float = Query(24, gt=0, le=24 * 90)) -> dict:
    return usage.summary(request.app.state.engine, hours)
