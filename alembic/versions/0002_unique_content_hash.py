"""T2: one live document per content hash (A13)

The index is on the current hash of live documents, not on every version: C3 may restore older
content as a new version, and a deleted document may be uploaded again as a new one (A19).

Revision ID: 0002
Revises: 0001
"""
from alembic import op

revision = "0002"
down_revision = "0001"


def upgrade() -> None:
    op.execute("""
        alter table documents add column content_hash text;
        update documents d set content_hash = v.content_hash
          from document_versions v
         where v.document_id = d.id
           and v.number = (select max(number) from document_versions where document_id = d.id);
        alter table documents alter column content_hash set not null;
        create unique index documents_content_hash on documents (content_hash) where state <> 'Deleted';
    """)


def downgrade() -> None:
    op.execute("drop index documents_content_hash; alter table documents drop column content_hash;")
