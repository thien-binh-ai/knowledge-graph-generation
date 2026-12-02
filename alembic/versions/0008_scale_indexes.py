"""Scale: stored facts vectors and the indexes graph reads need at millions of nodes

- nodes.facts_embedding: the vector of a node's facts, stored on commit so mapping no longer embeds every node
  into worker memory at start (it was an in-process cache capped at 20k nodes).
- nodes_name_lower: exact name match in keyword_match (the GIN index on keywords serves the other half).
- nodes_name_trgm: substring search by name for the graph view.
- nodes_state_id: the graph view pages Active nodes by id.
- node_drafts_state: the graph view and stats count and list drafts by state.

Revision ID: 0008
Revises: 0007
"""
from alembic import op

revision = "0008"
down_revision = "0007"


def upgrade() -> None:
    op.execute("""
        create extension if not exists pg_trgm;
        alter table nodes add column facts_embedding vector(768);
        create index nodes_name_lower on nodes (lower(data ->> 'name')) where state = 'Active';
        create index nodes_name_trgm on nodes using gin (lower(data ->> 'name') gin_trgm_ops);
        create index nodes_state_id on nodes (state, id);
        create index node_drafts_state on node_drafts (state);
    """)


def downgrade() -> None:
    op.execute("""
        drop index node_drafts_state;
        drop index nodes_state_id;
        drop index nodes_name_trgm;
        drop index nodes_name_lower;
        alter table nodes drop column facts_embedding;
    """)
