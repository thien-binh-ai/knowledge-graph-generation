import os

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text

TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL", "postgresql+psycopg:///kg_test")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@pytest.fixture(scope="session")
def engine():
    """Fresh schema per test session, built by the real migrations."""
    eng = create_engine(TEST_DATABASE_URL)
    with eng.begin() as conn:
        conn.execute(text("drop schema public cascade; create schema public"))
    cfg = Config(os.path.join(ROOT, "alembic.ini"))
    cfg.set_main_option("script_location", os.path.join(ROOT, "alembic"))
    cfg.set_main_option("sqlalchemy.url", TEST_DATABASE_URL)
    command.upgrade(cfg, "head")
    yield eng
    eng.dispose()


_RESET = """
do $$ declare t text; begin
  select string_agg(tablename, ', ') into t from pg_tables
   where schemaname = 'public' and tablename not in ('alembic_version', 'prompt_versions', 'agent1_prompt', 'users');
  execute 'truncate ' || t || ' cascade';
  if to_regclass('prompt_versions') is not null then  -- keep the seeded Active version 1
    delete from prompt_versions where number > 1;
    update prompt_versions set state = 'Active', regression = null;
  end if;
  if to_regclass('users') is not null then  -- keep the seeded ADMIN account
    delete from users where username <> 'admin';
  end if;
end $$;
"""


@pytest.fixture
def db(engine):
    yield engine
    with engine.begin() as conn:
        conn.execute(text(_RESET))


@pytest.fixture(autouse=True)
def _default_test_env(monkeypatch):
    from kg.shared import settings
    monkeypatch.setattr(settings, "AUTO_APPROVE", False)
    monkeypatch.setattr(settings, "SILO_ENDPOINT", "")  # tests never reach the object store


@pytest.fixture(autouse=True)
def _no_live_fast_path(monkeypatch):
    """The chat fast path calls the model before the assistant agent; a test that does not script it gets a model
    that says "not a user-data turn", so the scripted agent answers and no test reaches the network."""
    class Off:
        def complete_json(self, system, user):
            return {"goal": "", "user_data": False, "targets": []}

    try:
        from kg.api import chat
    except ImportError:
        return
    monkeypatch.setattr(chat, "_fast_llm", lambda: Off())
