"""Every Alembic migration applies to a fresh PostgreSQL database, lands on the single head,
and the last step downgrades and re-upgrades cleanly. Runs only with ASAA_AP_POSTGRES_TEST_URL;
it creates and drops its own throwaway database on that server."""
import os
import subprocess
import sys
import uuid
from pathlib import Path

import pytest
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import make_url

ROOT = Path(__file__).resolve().parents[1]
URL = os.getenv("ASAA_AP_POSTGRES_TEST_URL")
pytestmark = pytest.mark.skipif(not URL, reason="requires ASAA_AP_POSTGRES_TEST_URL")


def _alembic(db_url: str, *args: str):
    env = {**os.environ, "ASAA_AP_DATABASE_URL": db_url, "ASAA_AP_ENVIRONMENT": "test"}
    return subprocess.run([sys.executable, "-m", "alembic", *args], cwd=ROOT, env=env, check=True, capture_output=True, text=True)


@pytest.fixture
def fresh_db():
    base = make_url(URL)
    name = f"asaa_mig_{uuid.uuid4().hex[:10]}"
    admin = create_engine(base.set(database="postgres"), isolation_level="AUTOCOMMIT")
    with admin.connect() as c:
        c.execute(text(f'CREATE DATABASE "{name}"'))
    url = base.set(database=name)
    try:
        yield url.render_as_string(hide_password=False)
    finally:
        with admin.connect() as c:
            c.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
        admin.dispose()


def test_all_migrations_apply_to_postgres_and_match_single_head(fresh_db):
    heads = ScriptDirectory.from_config(Config(str(ROOT / "alembic.ini"))).get_heads()
    assert len(heads) == 1, f"multiple alembic heads: {heads}"
    _alembic(fresh_db, "upgrade", "head")
    engine = create_engine(fresh_db)
    try:
        with engine.connect() as c:
            assert c.execute(text("select version_num from alembic_version")).scalar_one() == heads[0]
        tables = set(inspect(engine).get_table_names())
        assert {"ap_suppliers", "alembic_version"} <= tables
    finally:
        engine.dispose()
    _alembic(fresh_db, "downgrade", "-1")
    _alembic(fresh_db, "upgrade", "head")
