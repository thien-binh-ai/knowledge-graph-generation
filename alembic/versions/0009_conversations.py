"""Conversations and chat messages persisted per user_id.

Revision ID: 0009
Revises: 0008
"""
from alembic import op

revision = "0009"
down_revision = "0008"


def upgrade() -> None:
    op.execute("""
        create table conversations (
            id          uuid primary key,
            user_id     text not null,
            title       text not null,
            created_at  timestamptz not null default now(),
            updated_at  timestamptz not null default now()
        );
        create index conversations_user_updated on conversations (user_id, updated_at desc);

        create table conversation_messages (
            id              uuid primary key,
            conversation_id uuid not null references conversations(id) on delete cascade,
            seq             bigserial not null,
            role            text not null check (role in ('user', 'assistant')),
            text            text not null,
            status          text,
            sources         jsonb not null default '[]'::jsonb,
            actions         jsonb not null default '[]'::jsonb,
            created_at      timestamptz not null default now()
        );
        create index conversation_messages_conv_seq
            on conversation_messages (conversation_id, seq asc);
    """)


def downgrade() -> None:
    op.execute("""
        drop table conversation_messages;
        drop table conversations;
    """)
