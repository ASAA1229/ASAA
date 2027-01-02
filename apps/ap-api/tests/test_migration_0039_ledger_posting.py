"""Migration 0039 (ledger posting) keeps existing journals, stays usable by the previous application version, refuses a second journal for
one document event, downgrades and re-upgrades. SQLite always, PostgreSQL when configured. Rows are TEMPORARY / TEST DATA."""
import pytest
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import IntegrityError

from test_migration_rollback import alembic, db_url, insert, tables  # noqa: F401  (db_url is a fixture)

NEW_TABLES = {"gl_posting_profiles", "gl_posting_accounts"}
NEW_COLUMNS = {"source_event", "source_id", "posting_profile_id"}


def journal(c, key, **extra):
    insert(c, "gl_journals", id=key, organization_id="org-a", journal_number=key, currency="INR", description="TEST DATA", status="Posted", **extra)


def test_0039_upgrade_downgrade_reupgrade(db_url):  # noqa: F811
    alembic(db_url, "upgrade", "0039_ledger_posting")
    alembic(db_url, "downgrade", "-1")
    assert not NEW_TABLES & tables(db_url)
    engine = create_engine(db_url)
    with engine.begin() as c:
        journal(c, "old-1")
    engine.dispose()

    alembic(db_url, "upgrade", "0039_ledger_posting")
    engine = create_engine(db_url)
    assert NEW_TABLES <= tables(db_url) and NEW_COLUMNS <= {c["name"] for c in inspect(engine).get_columns("gl_journals")}
    with engine.begin() as c:
        journal(c, "old-2")  # as the previous version writes it: without the new columns
        journal(c, "doc-1", source_event="ap_invoice.approved", source_id="i1")
        journal(c, "doc-2", source_event="ar_invoice.issued", source_id="i1")
        insert(c, "gl_posting_profiles", id="p1", organization_id="org-a", area="ap", status="Approved")
        insert(c, "gl_posting_profiles", id="p2", organization_id="org-a", area="ap", status="Replaced")
    for write in (lambda c: journal(c, "doc-3", source_event="ap_invoice.approved", source_id="i1"),
                  lambda c: insert(c, "gl_posting_profiles", id="p3", organization_id="org-a", area="ap", status="Approved")):
        with pytest.raises(IntegrityError), engine.begin() as c:
            write(c)
    engine.dispose()

    alembic(db_url, "downgrade", "-1")
    engine = create_engine(db_url)
    with engine.connect() as c:
        assert c.execute(text("select count(*) from gl_journals")).scalar_one() == 4
    engine.dispose()
    alembic(db_url, "upgrade", "head")
    assert NEW_TABLES <= tables(db_url)
