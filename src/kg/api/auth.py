"""Authentication & Role-Based Authorization (ADMIN, USER) backed by PostgreSQL."""

import hashlib
import hmac
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel
from sqlalchemy import Engine, text
from sqlalchemy.exc import IntegrityError

router = APIRouter(prefix="/auth", tags=["auth"])

SESSION_TTL = timedelta(days=7)
VALID_ROLES = ("ADMIN", "USER")


@dataclass(frozen=True)
class AuthUser:
    id: str
    username: str
    role: str


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    dk = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=16384, r=8, p=1, dklen=32)
    return f"scrypt${salt.hex()}${dk.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        scheme, salt_hex, hash_hex = stored.split("$", 2)
        if scheme != "scrypt":
            return False
        salt = bytes.fromhex(salt_hex)
        expected = bytes.fromhex(hash_hex)
        actual = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=16384, r=8, p=1, dklen=len(expected))
        return hmac.compare_digest(actual, expected)
    except (ValueError, TypeError):
        return False


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _extract_bearer(request: Request) -> str | None:
    header = request.headers.get("authorization") or ""
    if not header.lower().startswith("bearer "):
        return None
    token = header[7:].strip()
    return token or None


def create_session(engine: Engine, user_id: str) -> str:
    token = secrets.token_urlsafe(32)
    expires_at = datetime.now(timezone.utc) + SESSION_TTL
    with engine.begin() as conn:
        conn.execute(
            text("""
                insert into auth_sessions (token_hash, user_id, expires_at)
                values (:th, :uid, :exp)
            """),
            {"th": _token_hash(token), "uid": user_id, "exp": expires_at},
        )
    return token


def resolve_user(engine: Engine, token: str | None) -> AuthUser | None:
    if not token:
        return None
    with engine.connect() as conn:
        row = conn.execute(
            text("""
                select u.id, u.username, u.role
                from auth_sessions s
                join users u on u.id = s.user_id
                where s.token_hash = :th and s.expires_at > now()
            """),
            {"th": _token_hash(token)},
        ).fetchone()
    if not row:
        return None
    return AuthUser(id=str(row.id), username=row.username, role=row.role)


def get_optional_user(request: Request) -> AuthUser | None:
    return resolve_user(request.app.state.engine, _extract_bearer(request))


def require_auth(request: Request) -> AuthUser:
    user = get_optional_user(request)
    if user is None:
        raise HTTPException(401, "Authentication required")
    return user


def require_role(*roles: str):
    allowed = set(roles)

    def _dependency(user: AuthUser = Depends(require_auth)) -> AuthUser:
        if user.role not in allowed:
            raise HTTPException(403, f"Forbidden: requires role {' or '.join(sorted(allowed))}")
        return user

    return _dependency


require_admin = require_role("ADMIN")


class Credentials(BaseModel):
    username: str
    password: str


class CreateUserBody(BaseModel):
    username: str
    password: str
    role: str = "USER"


@router.post("/login")
def login(body: Credentials, request: Request) -> dict:
    username = body.username.strip()
    if not username or not body.password:
        raise HTTPException(422, "Username and password are required")
    engine = request.app.state.engine
    with engine.connect() as conn:
        row = conn.execute(
            text("select id, username, password_hash, role from users where username = :u"),
            {"u": username},
        ).fetchone()
    if not row or not verify_password(body.password, row.password_hash):
        raise HTTPException(401, "Invalid username or password")
    token = create_session(engine, str(row.id))
    return {
        "token": token,
        "user": {"id": str(row.id), "username": row.username, "role": row.role},
    }


@router.post("/register", status_code=201)
def register(body: Credentials, request: Request) -> dict:
    username = body.username.strip()
    if len(username) < 2:
        raise HTTPException(422, "Username must be at least 2 characters")
    if len(body.password) < 6:
        raise HTTPException(422, "Password must be at least 6 characters")
    engine = request.app.state.engine
    uid = uuid4()
    pw_hash = hash_password(body.password)
    try:
        with engine.begin() as conn:
            conn.execute(
                text("""
                    insert into users (id, username, password_hash, role)
                    values (:id, :u, :pw, 'USER')
                """),
                {"id": uid, "u": username, "pw": pw_hash},
            )
    except IntegrityError as e:
        raise HTTPException(409, "Username already exists") from e
    token = create_session(engine, str(uid))
    return {
        "token": token,
        "user": {"id": str(uid), "username": username, "role": "USER"},
    }


@router.get("/me")
def me(user: AuthUser = Depends(require_auth)) -> dict:
    return {"id": user.id, "username": user.username, "role": user.role}


@router.post("/logout", status_code=204)
def logout(request: Request) -> Response:
    token = _extract_bearer(request)
    if token:
        with request.app.state.engine.begin() as conn:
            conn.execute(text("delete from auth_sessions where token_hash = :th"), {"th": _token_hash(token)})
    return Response(status_code=204)


@router.get("/users")
def list_users(request: Request, _: AuthUser = Depends(require_admin)) -> list[dict]:
    with request.app.state.engine.connect() as conn:
        rows = conn.execute(
            text("select id, username, role, created_at from users order by created_at asc")
        ).fetchall()
    return [
        {"id": str(r.id), "username": r.username, "role": r.role, "created_at": r.created_at.isoformat()}
        for r in rows
    ]


@router.post("/users", status_code=201)
def create_user(body: CreateUserBody, request: Request, _: AuthUser = Depends(require_admin)) -> dict:
    username = body.username.strip()
    role = body.role.strip().upper()
    if role not in VALID_ROLES:
        raise HTTPException(422, f"role must be one of {', '.join(VALID_ROLES)}")
    if len(username) < 2 or len(body.password) < 6:
        raise HTTPException(422, "Username (>=2 chars) and password (>=6 chars) required")
    uid = uuid4()
    try:
        with request.app.state.engine.begin() as conn:
            conn.execute(
                text("insert into users (id, username, password_hash, role) values (:id, :u, :pw, :r)"),
                {"id": uid, "u": username, "pw": hash_password(body.password), "r": role},
            )
    except IntegrityError as e:
        raise HTTPException(409, "Username already exists") from e
    return {"id": str(uid), "username": username, "role": role}
