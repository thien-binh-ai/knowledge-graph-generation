"""T8–T11: knowledge nodes, relations, commit idempotency

Revision ID: 0005
Revises: 0004
"""
from alembic import op

revision = "0005"
down_revision = "0004"


def upgrade() -> None:
    op.execute("""
        create table nodes (
            id uuid primary key,
            state text not null,                    -- Active | Merged | Retired
            merged_into uuid references nodes(id),  -- union-find parent pointer (§3 Root node)
            verification text not null,             -- agent | human
            embedding vector(768),
            embedding_model text,                   -- D8
            data jsonb not null,                    -- name, type, aliases, facts[{text, provenance[]}], keywords, invariants
            version int not null
        );
        -- D9: HNSW over non-merged nodes (Active roots, plus Retired ones that a new draft may revive, A10)
        create index nodes_embedding on nodes using hnsw (embedding vector_cosine_ops) where state <> 'Merged';
        create index nodes_merged_into on nodes (merged_into);
        create index nodes_keywords on nodes using gin ((data -> 'keywords'));
        create table committed_drafts (draft_id uuid primary key, node_id uuid not null);  -- D6

        create table relations (
            id uuid primary key,
            source uuid not null references nodes(id),
            type text not null,
            target uuid not null references nodes(id),
            state text not null,                    -- Active | Retired
            data jsonb not null,                    -- provenance[]
            version int not null
        );
        create unique index relations_one_active_triple on relations (source, type, target) where state = 'Active';
        create index relations_source on relations (source);
        create index relations_target on relations (target);
        create table committed_edges (edge_draft_id uuid primary key, relation_id uuid not null);  -- D6
    """)


def downgrade() -> None:
    op.execute("drop table committed_edges, relations, committed_drafts, nodes")
