"""T4–T12: batches, node and edge drafts, Agent 1 prompt versions (seed v1 Active)

Revision ID: 0004
Revises: 0003
"""
import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"

SEED_PROMPT = """You are Agent 1, a knowledge extractor. From the passages given, extract knowledge nodes:
concepts or entities, each with a name, a type, the facts the passages state about it (one statement each,
copied as closely as possible, never invented), keywords, and invariants (variables it defines or
requirements it states, e.g. "timeout <= 5 s"). Then propose typed, directed relations between nodes.
Reply with JSON only."""


def upgrade() -> None:
    op.execute("""
        create table batches (
            id uuid primary key,
            document_id uuid not null,
            version_number int not null,
            state text not null,
            prompt_version int not null,
            data jsonb not null,
            version int not null
        );
        create unique index batches_one_running on batches (document_id) where state = 'Running';  -- D4, A14

        create table node_drafts (
            id uuid primary key,
            batch_id uuid not null references batches(id),
            state text not null,
            data jsonb not null,
            version int not null
        );
        create index node_drafts_batch on node_drafts (batch_id);
        create index node_drafts_held_out on node_drafts (id) where state = 'HeldOut';  -- D9 review queue

        create table edge_drafts (
            id uuid primary key,
            batch_id uuid not null references batches(id),
            state text not null,
            source_draft uuid,
            target_draft uuid,
            data jsonb not null,
            version int not null
        );
        create index edge_drafts_batch on edge_drafts (batch_id);
        create index edge_drafts_source on edge_drafts (source_draft);
        create index edge_drafts_target on edge_drafts (target_draft);

        create table agent1_prompt (id text primary key, version int not null);
        insert into agent1_prompt values ('agent1', 1);
        create table prompt_versions (
            number int primary key,
            state text not null,
            text text not null,
            rules jsonb not null default '[]',
            batch_id uuid,
            regression jsonb,
            created_at timestamptz not null default now()
        );
        create unique index prompt_one_active on prompt_versions (state) where state = 'Active';
        create unique index prompt_one_candidate on prompt_versions (state) where state = 'Candidate';
    """)
    op.get_bind().execute(
        sa.text("insert into prompt_versions (number, state, text) values (1, 'Active', :t)"), {"t": SEED_PROMPT}
    )


def downgrade() -> None:
    op.execute("drop table prompt_versions, agent1_prompt, edge_drafts, node_drafts, batches")
