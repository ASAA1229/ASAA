"""Migration 0034 (tasks and project management) upgrades, keeps existing data, downgrades to 0033 and re-upgrades. Runs on SQLite always and on
PostgreSQL too when ASAA_AP_POSTGRES_TEST_URL is set (it creates and drops its own throwaway database). Rows are TEMPORARY / TEST DATA."""
import os
import subprocess
import sys
import uuid
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path

import pytest
import sqlalchemy as sa
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import make_url

ROOT = Path(__file__).resolve().parents[1]
PG_URL = os.getenv("ASAA_AP_POSTGRES_TEST_URL")
PREV, HEAD_ADDITION = "0033_projects_time_billing", "0034_tasks_project_management"
NEW_TABLES = {"dlv_project_members", "dlv_tasks", "dlv_task_dependencies", "dlv_task_comments", "dlv_attachments"}
NEW_PROJECT_COLUMNS = {"description", "priority", "start_date", "due_date", "archived", "budget_amount"}


def alembic(url: str, *args: str):
    env = {**os.environ, "ASAA_AP_DATABASE_URL": url, "ASAA_AP_ENVIRONMENT": "test"}
    return subprocess.run([sys.executable, "-m", "alembic", *args], cwd=ROOT, env=env, check=True, capture_output=True, text=True)


@pytest.fixture(params=["sqlite", pytest.param("postgresql", marks=pytest.mark.skipif(not PG_URL, reason="requires ASAA_AP_POSTGRES_TEST_URL"))])
def db_url(request, tmp_path):
    if request.param == "sqlite":
        yield f"sqlite:///{(tmp_path / 'rollback.db').as_posix()}"
        return
    base = make_url(PG_URL)
    name = f"asaa_rb_{uuid.uuid4().hex[:10]}"
    admin = create_engine(base.set(database="postgres"), isolation_level="AUTOCOMMIT")
    with admin.connect() as c:
        c.execute(text(f'CREATE DATABASE "{name}"'))
    try:
        yield base.set(database=name).render_as_string(hide_password=False)
    finally:
        with admin.connect() as c:
            c.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
        admin.dispose()


def insert(conn, table_name: str, **given):
    """Insert a row, filling every other NOT NULL column without a default with a neutral value (reflects the live schema)."""
    table = sa.Table(table_name, sa.MetaData(), autoload_with=conn)
    values = dict(given)
    for col in table.columns:
        if col.name in values or col.nullable or col.server_default is not None:
            continue
        t = col.type
        if isinstance(t, sa.Boolean):
            values[col.name] = False
        elif isinstance(t, sa.DateTime):
            values[col.name] = datetime.now(timezone.utc)
        elif isinstance(t, sa.Date):
            values[col.name] = date.today()
        elif isinstance(t, sa.Numeric):
            values[col.name] = Decimal("0")
        elif isinstance(t, sa.Integer):
            values[col.name] = 1
        else:
            values[col.name] = "INR" if getattr(t, "length", 0) == 3 else "x"
    conn.execute(table.insert().values(**values))


def tables(url: str) -> set[str]:
    engine = create_engine(url)
    try:
        return set(inspect(engine).get_table_names())
    finally:
        engine.dispose()


def project_columns(url: str) -> set[str]:
    engine = create_engine(url)
    try:
        return {c["name"] for c in inspect(engine).get_columns("dlv_projects")}
    finally:
        engine.dispose()


def test_0034_upgrade_keeps_projects_downgrade_removes_only_its_objects_and_reupgrade_restores_defaults(db_url):
    alembic(db_url, "upgrade", PREV)
    assert not NEW_TABLES & tables(db_url) and not NEW_PROJECT_COLUMNS & project_columns(db_url)
    engine = create_engine(db_url)
    with engine.begin() as c:
        insert(c, "ar_customers", id="c1", organization_id="org-a", legal_name="TEST DATA customer")
        insert(c, "dlv_engagements", id="e1", organization_id="org-a", customer_id="c1", code="ENG-RB", title="TEST DATA")
        insert(c, "dlv_projects", id="p1", organization_id="org-a", code="PRJ-RB", name="TEST DATA project", engagement_id="e1")
    engine.dispose()

    alembic(db_url, "upgrade", "head")
    assert NEW_TABLES <= tables(db_url) and NEW_PROJECT_COLUMNS <= project_columns(db_url)
    engine = create_engine(db_url)
    with engine.begin() as c:
        row = c.execute(text("select priority, archived, due_date from dlv_projects where id='p1'")).one()
        assert row[0] == "Medium" and not row[1] and row[2] is None  # existing rows get safe defaults
        insert(c, "dlv_tasks", id="t1", organization_id="org-a", project_id="p1", code="T1", title="TEST DATA task", status="Pending", priority="Low")
        insert(c, "dlv_tasks", id="t2", organization_id="org-a", project_id="p1", code="T2", title="TEST DATA task 2", status="Pending", priority="Low", parent_task_id="t1")
        insert(c, "dlv_task_dependencies", organization_id="org-a", id="d1", task_id="t2", depends_on_task_id="t1")
        c.execute(text("update dlv_projects set priority='Critical', archived=:a where id='p1'"), {"a": True})
    engine.dispose()

    alembic(db_url, "downgrade", PREV)  # one transaction on PostgreSQL; drops only what 0034 added
    assert not NEW_TABLES & tables(db_url) and not NEW_PROJECT_COLUMNS & project_columns(db_url)
    engine = create_engine(db_url)
    with engine.connect() as c:
        assert c.execute(text("select code, name from dlv_projects")).all() == [("PRJ-RB", "TEST DATA project")]  # the project itself survives
        assert c.execute(text("select version_num from alembic_version")).scalar_one() == PREV
    engine.dispose()

    alembic(db_url, "upgrade", "head")
    engine = create_engine(db_url)
    with engine.connect() as c:
        assert c.execute(text("select priority from dlv_projects where id='p1'")).scalar_one() == "Medium"  # task data was discarded by the downgrade
        assert c.execute(text("select count(*) from dlv_tasks")).scalar_one() == 0
    engine.dispose()


def test_a_failing_upgrade_step_leaves_no_partial_schema_on_postgresql(db_url, monkeypatch):
    """Transactional DDL: on PostgreSQL a failure inside 0034 rolls back the whole revision. SQLite cannot, so it is only checked there for the happy path."""
    if make_url(db_url).get_backend_name() != "postgresql":
        pytest.skip("transactional DDL is a PostgreSQL property")
    alembic(db_url, "upgrade", PREV)
    engine = create_engine(db_url)
    with engine.begin() as c:
        c.execute(text("create table dlv_attachments (id varchar(36) primary key)"))  # collides with the last table 0034 creates
    engine.dispose()
    with pytest.raises(subprocess.CalledProcessError):
        alembic(db_url, "upgrade", "head")
    assert not (NEW_TABLES - {"dlv_attachments"}) & tables(db_url) and not NEW_PROJECT_COLUMNS & project_columns(db_url)
