"""T15: mapping requests (kept as the request/candidate log, §8 C19 History)

Revision ID: 0006
Revises: 0005
"""
from alembic import op

revision = "0006"
down_revision = "0005"


def upgrade() -> None:
    op.execute("""
        create table mapping_requests (
            id uuid primary key,
            state text not null,  -- Received | Mapped | NoMatch
            data jsonb not null,  -- input, signals, candidates
            created_at timestamptz not null default now(),
            version int not null
        );
    """)


def downgrade() -> None:
    op.execute("drop table mapping_requests")
