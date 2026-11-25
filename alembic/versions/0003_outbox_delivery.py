"""T3: outbox delivery bookkeeping, passages, document parse state

Revision ID: 0003
Revises: 0002
"""
from alembic import op

revision = "0003"
down_revision = "0002"


def upgrade() -> None:
    op.execute("""
        create extension if not exists vector;

        alter table outbox
          add column attempts int not null default 0,
          add column next_attempt_at timestamptz not null default now(),
          add column last_error text;
        drop index outbox_undelivered;
        create index outbox_due on outbox (next_attempt_at, id) where delivered_at is null;

        alter table documents
          add column built_version int,
          add column pending_filename text,
          add column pending_content bytea;
        alter table document_versions add column parsed boolean not null default false;

        create table passages (
            id uuid not null,
            document_id uuid not null,
            version_number int not null,
            position int not null,
            text text not null,
            embedding vector(768) not null,
            embedding_model text not null,  -- D8
            primary key (document_id, version_number, id),
            foreign key (document_id, version_number) references document_versions (document_id, number)
        );
        create index passages_by_id on passages (id);
    """)


def downgrade() -> None:
    op.execute("""
        drop table passages;
        alter table document_versions drop column parsed;
        alter table documents drop column built_version, drop column pending_filename, drop column pending_content;
        drop index outbox_due;
        alter table outbox drop column attempts, drop column next_attempt_at, drop column last_error;
        create index outbox_undelivered on outbox (id) where delivered_at is null;
    """)
