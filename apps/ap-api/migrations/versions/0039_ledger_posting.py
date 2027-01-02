"""Additive: posting accounts (which ledger account each kind of amount goes to) and the link from a journal to its source document.

Two new tables, three nullable columns and one unique index. Existing journals keep NULL in the new columns, and an application version
from before this migration runs unchanged on the new schema. Nothing is seeded."""
from alembic import op
import sqlalchemy as sa

revision = "0039_ledger_posting"
# 0038_data_protection is on an open pull request. Whichever of the two merges second must point at the other, so there is one head.
down_revision = "0037_access_requests"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "gl_posting_profiles",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("organization_id", sa.String(128), nullable=False),
        sa.Column("area", sa.String(16), nullable=False),
        sa.Column("start_date", sa.Date, nullable=False),
        sa.Column("status", sa.String(24), nullable=False),
        sa.Column("created_by", sa.String(128), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("reviewed_by", sa.String(128)),
        sa.Column("reviewed_at", sa.DateTime(timezone=True)),
        sa.Column("review_reason", sa.String(500)),
        sa.Column("ended_by", sa.String(128)),
        sa.Column("ended_at", sa.DateTime(timezone=True)),
        sa.Column("end_reason", sa.String(500)),
        sa.Column("version", sa.Integer, nullable=False),
    )
    op.create_index("ix_gl_posting_profile_org_area", "gl_posting_profiles", ["organization_id", "area", "status"])
    op.create_index("uq_gl_posting_profile_active", "gl_posting_profiles", ["organization_id", "area"], unique=True,
                    postgresql_where=sa.text("status = 'Approved'"), sqlite_where=sa.text("status = 'Approved'"))
    op.create_table(
        "gl_posting_accounts",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("organization_id", sa.String(128), nullable=False),
        sa.Column("profile_id", sa.String(36), sa.ForeignKey("gl_posting_profiles.id", ondelete="CASCADE"), nullable=False),
        sa.Column("key", sa.String(40), nullable=False),
        sa.Column("detail", sa.String(80), nullable=False),
        sa.Column("account_id", sa.String(36), sa.ForeignKey("gl_accounts.id"), nullable=False),
        sa.UniqueConstraint("profile_id", "key", "detail", name="uq_gl_posting_account_key"),
    )
    op.add_column("gl_journals", sa.Column("source_event", sa.String(40)))
    op.add_column("gl_journals", sa.Column("source_id", sa.String(36)))
    op.add_column("gl_journals", sa.Column("posting_profile_id", sa.String(36)))
    # The database itself refuses a second journal for the same event of the same document. NULLs (manual journals) never collide.
    op.create_index("uq_gl_journal_source", "gl_journals", ["organization_id", "source_event", "source_id"], unique=True)


def downgrade():
    op.drop_index("uq_gl_journal_source", table_name="gl_journals")
    op.drop_column("gl_journals", "posting_profile_id")
    op.drop_column("gl_journals", "source_id")
    op.drop_column("gl_journals", "source_event")
    op.drop_table("gl_posting_accounts")
    op.drop_index("uq_gl_posting_profile_active", table_name="gl_posting_profiles")
    op.drop_index("ix_gl_posting_profile_org_area", table_name="gl_posting_profiles")
    op.drop_table("gl_posting_profiles")
