"""Token usage of every LLM call, for the token meter in the admin header.

Revision ID: 0011
Revises: 0010
"""
from alembic import op

revision = "0011"
down_revision = "0010"


def upgrade() -> None:
    op.execute("""
        create table llm_usage (
            id            bigserial primary key,
            at            timestamptz not null default now(),
            agent         text not null,
            model         text not null,
            input_tokens  integer not null default 0,
            output_tokens integer not null default 0,
            cache_read    integer not null default 0,
            cache_write   integer not null default 0
        );
        create index llm_usage_at on llm_usage (at);
    """)


def downgrade() -> None:
    op.execute("drop table llm_usage")
