"""Prompt tracking (ADMIN): every prompt users sent to the Assistant chat, as a filterable table and an Excel export."""

from datetime import date, datetime, timedelta, timezone
from io import BytesIO

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import StreamingResponse
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from sqlalchemy import Engine, text

from kg.api.auth import AuthUser, require_admin

router = APIRouter(prefix="/prompts", tags=["prompts"])

EXPORT_LIMIT = 50_000

# conversations.user_id is text: the authenticated user's uuid, or a free-form id from anonymous chat.
# The reply is the first assistant message after the prompt in the same conversation.
_FROM = """
    from conversation_messages m
    join conversations c on c.id = m.conversation_id
    left join users u on u.id::text = c.user_id
    left join lateral (
        select r.text, r.status
        from conversation_messages r
        where r.conversation_id = m.conversation_id and r.role = 'assistant' and r.seq > m.seq
        order by r.seq asc
        limit 1
    ) reply on true
"""


def _where(q: str | None, user_id: str | None, date_from: date | None, date_to: date | None) -> tuple[str, dict]:
    clauses = ["m.role = 'user'"]
    params: dict = {}
    if q and q.strip():
        clauses.append("m.text ilike :q")
        params["q"] = f"%{q.strip()}%"
    if user_id and user_id.strip():
        clauses.append("c.user_id = :uid")
        params["uid"] = user_id.strip()
    if date_from:
        clauses.append("m.created_at >= :dfrom")
        params["dfrom"] = datetime.combine(date_from, datetime.min.time())
    if date_to:  # inclusive: the whole of the last day
        clauses.append("m.created_at < :dto")
        params["dto"] = datetime.combine(date_to + timedelta(days=1), datetime.min.time())
    return " and ".join(clauses), params


def _select(engine: Engine, where: str, params: dict, limit: int, offset: int) -> list[dict]:
    with engine.connect() as conn:
        rows = conn.execute(
            text(f"""
                select m.id, m.text, m.created_at, c.id as conversation_id, c.title as conversation_title,
                       c.user_id, u.username, reply.text as reply_text, reply.status as reply_status
                {_FROM}
                where {where}
                order by m.created_at desc, m.seq desc
                limit :limit offset :offset
            """),
            {**params, "limit": limit, "offset": offset},
        ).fetchall()
    return [
        {
            "id": str(r.id),
            "text": r.text,
            "created_at": r.created_at.isoformat(),
            "conversation_id": str(r.conversation_id),
            "conversation_title": r.conversation_title,
            "user_id": r.user_id,
            "username": r.username,
            "reply_text": r.reply_text,
            "reply_status": r.reply_status,
        }
        for r in rows
    ]


@router.get("")
def list_prompts(
    request: Request,
    q: str | None = Query(None),
    user_id: str | None = Query(None),
    date_from: date | None = Query(None),
    date_to: date | None = Query(None),
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0),
    _: AuthUser = Depends(require_admin),
) -> dict:
    engine = request.app.state.engine
    where, params = _where(q, user_id, date_from, date_to)
    with engine.connect() as conn:
        total = conn.execute(text(f"select count(*) {_FROM} where {where}"), params).scalar_one()
        users = conn.execute(
            text(f"""
                select c.user_id, max(u.username) as username, count(*) as prompts
                {_FROM}
                where m.role = 'user'
                group by c.user_id
                order by prompts desc
            """)
        ).fetchall()
    return {
        "total": total,
        "prompts": _select(engine, where, params, limit, offset),
        "users": [{"user_id": u.user_id, "username": u.username, "prompts": u.prompts} for u in users],
    }


@router.get("/export.xlsx")
def export_prompts(
    request: Request,
    q: str | None = Query(None),
    user_id: str | None = Query(None),
    date_from: date | None = Query(None),
    date_to: date | None = Query(None),
    _: AuthUser = Depends(require_admin),
) -> StreamingResponse:
    where, params = _where(q, user_id, date_from, date_to)
    rows = _select(request.app.state.engine, where, params, EXPORT_LIMIT, 0)

    wb = Workbook()
    ws = wb.active
    ws.title = "Prompts"
    headers = ["#", "Time (UTC)", "User", "User ID", "Prompt", "Reply status", "Reply", "Conversation", "Conversation ID"]
    widths = [6, 20, 18, 38, 70, 14, 70, 40, 38]
    ws.append(headers)
    for i, w in enumerate(widths, start=1):
        ws.column_dimensions[ws.cell(row=1, column=i).column_letter].width = w
    for cell in ws[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="1F2937")
    for n, r in enumerate(rows, start=1):
        ws.append([
            n,
            datetime.fromisoformat(r["created_at"]).astimezone(timezone.utc).replace(tzinfo=None),
            r["username"] or "",
            r["user_id"],
            _cell_text(r["text"]),
            r["reply_status"] or "",
            _cell_text(r["reply_text"] or ""),
            r["conversation_title"],
            r["conversation_id"],
        ])
    wrap = Alignment(wrap_text=True, vertical="top")
    for row in ws.iter_rows(min_row=2):
        row[1].number_format = "yyyy-mm-dd hh:mm:ss"
        for cell in row:
            cell.alignment = wrap
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = ws.dimensions

    buf = BytesIO()
    wb.save(buf)
    buf.seek(0)
    filename = f"prompts-{datetime.now():%Y%m%d-%H%M}.xlsx"
    return StreamingResponse(
        buf,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


def _cell_text(value: str) -> str:
    """Excel caps a cell at 32,767 characters and rejects control characters."""
    clean = "".join(ch for ch in value if ch in "\t\n\r" or ord(ch) >= 32)
    return clean[:32_000]
