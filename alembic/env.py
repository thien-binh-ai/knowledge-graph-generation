from alembic import context
from sqlalchemy import create_engine

from kg.shared.settings import DATABASE_URL

url = context.config.get_main_option("sqlalchemy.url") or DATABASE_URL

with create_engine(url).begin() as conn:
    context.configure(connection=conn)
    with context.begin_transaction():
        context.run_migrations()
