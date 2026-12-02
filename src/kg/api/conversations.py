"""Conversation persistence per user_id: list, read, create, rename, delete."""

import json
import re
from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException, Query, Request, Response
from pydantic import BaseModel
from sqlalchemy import Engine, text

from kg.api.auth import get_optional_user

router = APIRouter(prefix="/conversations", tags=["conversations"])


def effective_user_id(request: Request, requested_user_id: str | None) -> str:
    """When logged in as USER, always scope to the authenticated user's id to prevent spoofing."""
    auth_user = get_optional_user(request)
    if auth_user is not None:
        if auth_user.role == "USER":
            return auth_user.id
        return (requested_user_id or "").strip() or auth_user.id
    return _require_user(requested_user_id or "")


def make_title(message: str) -> str:
    clean = re.sub(r"\s+", " ", (message or "")).strip()
    if not clean:
        return "New conversation"
    return f"{clean[:52]}…" if len(clean) > 52 else clean


def _parse_uuid(raw: str) -> UUID:
    try:
        return UUID(raw)
    except ValueError as e:
        raise HTTPException(404, "conversation not found") from e


def _require_user(user_id: str) -> str:
    uid = (user_id or "").strip()
    if not uid:
        raise HTTPException(422, "user_id is required")
    return uid


def _conv_row(row) -> dict:
    return {
        "id": str(row.id),
        "user_id": row.user_id,
        "title": row.title,
        "created_at": row.created_at.isoformat(),
        "updated_at": row.updated_at.isoformat(),
    }


def _msg_row(row) -> dict:
    return {
        "id": str(row.id),
        "role": row.role,
        "text": row.text,
        "status": row.status,
        "sources": row.sources or [],
        "actions": row.actions or [],
        "created_at": row.created_at.isoformat(),
    }


def ensure_conversation(engine: Engine, user_id: str, conversation_id: str | None, first_message: str) -> tuple[str, str]:
    """Return (conversation_id, title) owned by user_id, creating one when conversation_id is None."""
    uid = _require_user(user_id)
    if conversation_id:
        cid = _parse_uuid(conversation_id)
        with engine.connect() as conn:
            row = conn.execute(
                text("select id, title from conversations where id = :id and user_id = :uid"),
                {"id": cid, "uid": uid},
            ).fetchone()
        if not row:
            raise HTTPException(404, "conversation not found")
        return str(row.id), row.title

    cid = uuid4()
    title = make_title(first_message)
    with engine.begin() as conn:
        conn.execute(
            text("insert into conversations (id, user_id, title) values (:id, :uid, :title)"),
            {"id": cid, "uid": uid, "title": title},
        )
    return str(cid), title


def load_turns(engine: Engine, conversation_id: str, user_id: str) -> list[dict]:
    cid = _parse_uuid(conversation_id)
    uid = _require_user(user_id)
    with engine.connect() as conn:
        owner = conn.execute(
            text("select 1 from conversations where id = :id and user_id = :uid"),
            {"id": cid, "uid": uid},
        ).fetchone()
        if not owner:
            raise HTTPException(404, "conversation not found")
        rows = conn.execute(
            text("""
                select id, role, text, status, sources, actions, created_at
                from conversation_messages
                where conversation_id = :cid
                order by seq asc
            """),
            {"cid": cid},
        ).fetchall()
    return [_msg_row(r) for r in rows]


def append_message(
    engine: Engine,
    conversation_id: str,
    role: str,
    content: str,
    *,
    status: str | None = None,
    sources: list | None = None,
    actions: list | None = None,
) -> dict:
    """Persist a single user or assistant message and bump conversation updated_at."""
    cid = _parse_uuid(conversation_id)
    mid = uuid4()
    with engine.begin() as conn:
        count = conn.execute(
            text("select count(*) from conversation_messages where conversation_id = :cid"),
            {"cid": cid},
        ).scalar_one()
        row = conn.execute(
            text("""
                insert into conversation_messages (id, conversation_id, role, text, status, sources, actions)
                values (:id, :cid, :role, :text, :status, cast(:sources as jsonb), cast(:actions as jsonb))
                returning id, role, text, status, sources, actions, created_at
            """),
            {
                "id": mid,
                "cid": cid,
                "role": role,
                "text": content,
                "status": status,
                "sources": json.dumps(sources or [], ensure_ascii=False),
                "actions": json.dumps(actions or [], ensure_ascii=False),
            },
        ).fetchone()
        if count == 0 and role == "user":
            conn.execute(
                text("""
                    update conversations
                    set title = case when title = 'New conversation' then :title else title end,
                        updated_at = now()
                    where id = :cid
                """),
                {"cid": cid, "title": make_title(content)},
            )
        else:
            conn.execute(text("update conversations set updated_at = now() where id = :cid"), {"cid": cid})
    return _msg_row(row)


class CreateConversationBody(BaseModel):
    user_id: str | None = None
    title: str | None = None


class RenameConversationBody(BaseModel):
    user_id: str | None = None
    title: str


@router.get("")
def list_conversations(request: Request, user_id: str | None = Query(None)) -> list[dict]:
    uid = effective_user_id(request, user_id)
    with request.app.state.engine.connect() as conn:
        rows = conn.execute(
            text("""
                select id, user_id, title, created_at, updated_at
                from conversations
                where user_id = :uid
                order by updated_at desc, created_at desc
            """),
            {"uid": uid},
        ).fetchall()
    return [_conv_row(r) for r in rows]


@router.post("", status_code=201)
def create_conversation(request: Request, body: CreateConversationBody) -> dict:
    uid = effective_user_id(request, body.user_id)
    cid = uuid4()
    title = make_title(body.title or "")
    with request.app.state.engine.begin() as conn:
        row = conn.execute(
            text("""
                insert into conversations (id, user_id, title)
                values (:id, :uid, :title)
                returning id, user_id, title, created_at, updated_at
            """),
            {"id": cid, "uid": uid, "title": title},
        ).fetchone()
    return {**_conv_row(row), "turns": []}


@router.get("/{conversation_id}")
def get_conversation(request: Request, conversation_id: str, user_id: str | None = Query(None)) -> dict:
    cid = _parse_uuid(conversation_id)
    uid = effective_user_id(request, user_id)
    with request.app.state.engine.connect() as conn:
        row = conn.execute(
            text("""
                select id, user_id, title, created_at, updated_at
                from conversations
                where id = :id and user_id = :uid
            """),
            {"id": cid, "uid": uid},
        ).fetchone()
        if not row:
            raise HTTPException(404, "conversation not found")
        msgs = conn.execute(
            text("""
                select id, role, text, status, sources, actions, created_at
                from conversation_messages
                where conversation_id = :cid
                order by seq asc
            """),
            {"cid": cid},
        ).fetchall()
    return {**_conv_row(row), "turns": [_msg_row(m) for m in msgs]}


@router.patch("/{conversation_id}")
def rename_conversation(request: Request, conversation_id: str, body: RenameConversationBody) -> dict:
    cid = _parse_uuid(conversation_id)
    uid = effective_user_id(request, body.user_id)
    title = body.title.strip()
    if not title:
        raise HTTPException(422, "title cannot be empty")
    with request.app.state.engine.begin() as conn:
        row = conn.execute(
            text("""
                update conversations
                set title = :title, updated_at = now()
                where id = :id and user_id = :uid
                returning id, user_id, title, created_at, updated_at
            """),
            {"id": cid, "uid": uid, "title": title},
        ).fetchone()
    if not row:
        raise HTTPException(404, "conversation not found")
    return _conv_row(row)


@router.delete("/{conversation_id}", status_code=204)
def delete_conversation(request: Request, conversation_id: str, user_id: str | None = Query(None)) -> Response:
    cid = _parse_uuid(conversation_id)
    uid = effective_user_id(request, user_id)
    with request.app.state.engine.begin() as conn:
        res = conn.execute(
            text("delete from conversations where id = :id and user_id = :uid"),
            {"id": cid, "uid": uid},
        )
    if res.rowcount == 0:
        raise HTTPException(404, "conversation not found")
    return Response(status_code=204)
