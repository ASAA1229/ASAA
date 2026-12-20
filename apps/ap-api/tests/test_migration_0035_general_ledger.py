"""Migration 0035 (general ledger) upgrades, keeps existing data, enforces the one-sided line constraint, downgrades to 0034 and re-upgrades.
Runs on SQLite always and on PostgreSQL too when ASAA_AP_POSTGRES_TEST_URL is set. Rows are TEMPORARY / TEST DATA."""
import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import IntegrityError

from test_migration_rollback import alembic, db_url, insert, tables  # noqa: F401  (db_url is a fixture)

PREV = "0034_tasks_project_management"
GL_TABLES = {"gl_accounts", "gl_periods", "gl_journals", "gl_journal_lines"}


def test_0035_upgrade_downgrade_reupgrade(db_url):  # noqa: F811
    alembic(db_url, "upgrade", PREV)
    assert not GL_TABLES & tables(db_url)
    engine = create_engine(db_url)
    with engine.begin() as c:
        insert(c, "ar_customers", id="c1", organization_id="org-a", legal_name="TEST DATA customer")
    engine.dispose()

    alembic(db_url, "upgrade", "head")
    assert GL_TABLES <= tables(db_url)
    engine = create_engine(db_url)
    with engine.begin() as c:
        insert(c, "gl_accounts", id="a1", organization_id="org-a", code="1000", name="TEST DATA cash", account_type="asset")
        insert(c, "gl_accounts", id="a2", organization_id="org-a", code="3000", name="TEST DATA capital", account_type="equity")
        insert(c, "gl_journals", id="j1", organization_id="org-a", journal_number="JE-1", currency="INR", description="TEST DATA", status="Draft")
        insert(c, "gl_journal_lines", id="l1", organization_id="org-a", journal_id="j1", line_no=1, account_id="a1", debit=5, credit=0)
    with pytest.raises(IntegrityError):
        with engine.begin() as c:  # a line cannot carry both a debit and a credit
            insert(c, "gl_journal_lines", id="l2", organization_id="org-a", journal_id="j1", line_no=2, account_id="a2", debit=5, credit=5)
    with pytest.raises(IntegrityError):
        with engine.begin() as c:
            insert(c, "gl_accounts", id="a3", organization_id="org-a", code="9", name="x", account_type="bogus")
    engine.dispose()

    alembic(db_url, "downgrade", PREV)
    assert not GL_TABLES & tables(db_url)
    engine = create_engine(db_url)
    with engine.connect() as c:
        assert c.execute(text("select legal_name from ar_customers")).scalar_one() == "TEST DATA customer"
    engine.dispose()
    alembic(db_url, "upgrade", "head")
    assert GL_TABLES <= tables(db_url)
