"""T1: documents, document_versions, outbox

Revision ID: 0001
Revises:
"""
from alembic import op

revision = "0001"
down_revision = None


def upgrade() -> None:
    op.execute("""
        create table documents (
            id uuid primary key,
            state text not null,
            version int not null default 0  -- optimistic lock (D4)
        );
        create table document_versions (
            document_id uuid not null references documents(id),
            number int not null,
            filename text not null,
            content bytea not null,
            content_hash text not null,
            primary key (document_id, number)
        );
        create table outbox (
            id uuid primary key,
            name text not null,
            payload jsonb not null,
            occurred_at timestamptz not null,
            delivered_at timestamptz
        );
        create index outbox_undelivered on outbox (id) where delivered_at is null;
    """)


def downgrade() -> None:
    op.execute("drop table outbox; drop table document_versions; drop table documents;")
