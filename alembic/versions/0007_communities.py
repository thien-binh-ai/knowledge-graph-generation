"""Graph communities and their summaries, for global questions (GraphRAG-style global search)

Revision ID: 0007
Revises: 0006
"""
from alembic import op

revision = "0007"
down_revision = "0006"


def upgrade() -> None:
    op.execute("""
        create table communities (
            id uuid primary key,
            data jsonb not null,  -- title, summary, findings[{text, nodes[]}], node_ids[]
            built_at timestamptz not null default now()
        );
    """)


def downgrade() -> None:
    op.execute("drop table communities")
