"""Users table, auth sessions, and default admin account (admin / cse123456).

Revision ID: 0010
Revises: 0009
"""
import hashlib
import secrets
from uuid import uuid4

from alembic import op
from sqlalchemy import text

revision = "0010"
down_revision = "0009"


def _hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    dk = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=16384, r=8, p=1, dklen=32)
    return f"scrypt${salt.hex()}${dk.hex()}"


def upgrade() -> None:
    op.execute("""
        create table users (
            id            uuid primary key,
            username      text not null unique,
            password_hash text not null,
            role          text not null check (role in ('ADMIN', 'USER')),
            created_at    timestamptz not null default now()
        );

        create table auth_sessions (
            token_hash  text primary key,
            user_id     uuid not null references users(id) on delete cascade,
            created_at  timestamptz not null default now(),
            expires_at  timestamptz not null
        );
        create index auth_sessions_user_id on auth_sessions (user_id);
    """)

    conn = op.get_bind()
    conn.execute(
        text("""
            insert into users (id, username, password_hash, role)
            values (:id, 'admin', :pw_hash, 'ADMIN')
            on conflict (username) do nothing
        """),
        {"id": uuid4(), "pw_hash": _hash_password("cse123456")},
    )


def downgrade() -> None:
    op.execute("""
        drop table auth_sessions;
        drop table users;
    """)
