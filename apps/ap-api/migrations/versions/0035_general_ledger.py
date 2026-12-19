"""Additive: general ledger (chart of accounts, accounting periods, journals and journal lines). No rows are seeded."""
from alembic import op
import sqlalchemy as sa

revision = "0035_general_ledger"
down_revision = "0034_tasks_project_management"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "gl_accounts",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("organization_id", sa.String(128), nullable=False),
        sa.Column("code", sa.String(32), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("account_type", sa.String(16), nullable=False),
        sa.Column("parent_id", sa.String(36), sa.ForeignKey("gl_accounts.id")),
        sa.Column("is_postable", sa.Boolean, nullable=False),
        sa.Column("is_active", sa.Boolean, nullable=False),
        sa.Column("description", sa.String(500)),
        sa.Column("created_by", sa.String(128), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("version", sa.Integer, nullable=False),
        sa.UniqueConstraint("organization_id", "code", name="uq_gl_account_org_code"),
        sa.CheckConstraint("account_type in ('asset','liability','equity','income','expense')", name="ck_gl_account_type"),
    )
    op.create_index("ix_gl_accounts_organization_id", "gl_accounts", ["organization_id"])
    op.create_table(
        "gl_periods",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("organization_id", sa.String(128), nullable=False),
        sa.Column("code", sa.String(32), nullable=False),
        sa.Column("start_date", sa.Date, nullable=False),
        sa.Column("end_date", sa.Date, nullable=False),
        sa.Column("status", sa.String(12), nullable=False),
        sa.Column("created_by", sa.String(128), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("closed_by", sa.String(128)),
        sa.Column("closed_at", sa.DateTime(timezone=True)),
        sa.Column("reopened_by", sa.String(128)),
        sa.Column("reopen_reason", sa.String(500)),
        sa.Column("version", sa.Integer, nullable=False),
        sa.UniqueConstraint("organization_id", "code", name="uq_gl_period_org_code"),
        sa.CheckConstraint("end_date >= start_date", name="ck_gl_period_dates"),
    )
    op.create_index("ix_gl_periods_organization_id", "gl_periods", ["organization_id"])
    op.create_table(
        "gl_journals",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("organization_id", sa.String(128), nullable=False),
        sa.Column("journal_number", sa.String(40), nullable=False),
        sa.Column("idempotency_key", sa.String(200)),
        sa.Column("entry_date", sa.Date, nullable=False),
        sa.Column("period_id", sa.String(36), sa.ForeignKey("gl_periods.id")),
        sa.Column("currency", sa.String(3), nullable=False),
        sa.Column("description", sa.String(500), nullable=False),
        sa.Column("source_type", sa.String(24), nullable=False),
        sa.Column("source_reference", sa.String(128)),
        sa.Column("status", sa.String(12), nullable=False),
        sa.Column("total", sa.Numeric(18, 2), nullable=False),
        sa.Column("created_by", sa.String(128), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("posted_by", sa.String(128)),
        sa.Column("posted_at", sa.DateTime(timezone=True)),
        sa.Column("cancelled_by", sa.String(128)),
        sa.Column("reversal_of_id", sa.String(36)),
        sa.Column("reversed_by_id", sa.String(36)),
        sa.Column("version", sa.Integer, nullable=False),
        sa.UniqueConstraint("organization_id", "journal_number", name="uq_gl_journal_number"),
        sa.UniqueConstraint("organization_id", "idempotency_key", name="uq_gl_journal_idem"),
    )
    op.create_index("ix_gl_journals_organization_id", "gl_journals", ["organization_id"])
    op.create_index("ix_gl_journals_reversal_of_id", "gl_journals", ["reversal_of_id"])
    op.create_index("ix_gl_journal_org_status_date", "gl_journals", ["organization_id", "status", "entry_date"])
    op.create_table(
        "gl_journal_lines",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("organization_id", sa.String(128), nullable=False),
        sa.Column("journal_id", sa.String(36), sa.ForeignKey("gl_journals.id", ondelete="CASCADE"), nullable=False),
        sa.Column("line_no", sa.Integer, nullable=False),
        sa.Column("account_id", sa.String(36), sa.ForeignKey("gl_accounts.id"), nullable=False),
        sa.Column("debit", sa.Numeric(18, 2), nullable=False),
        sa.Column("credit", sa.Numeric(18, 2), nullable=False),
        sa.Column("description", sa.String(300)),
        sa.Column("cost_center", sa.String(64)),
        sa.Column("project_code", sa.String(64)),
        sa.CheckConstraint("debit >= 0 and credit >= 0 and (debit = 0 or credit = 0) and (debit > 0 or credit > 0)", name="ck_gl_line_one_side"),
    )
    op.create_index("ix_gl_journal_lines_journal_id", "gl_journal_lines", ["journal_id"])
    op.create_index("ix_gl_line_org_account", "gl_journal_lines", ["organization_id", "account_id"])


def downgrade():
    op.drop_table("gl_journal_lines")
    op.drop_table("gl_journals")
    op.drop_table("gl_periods")
    op.drop_table("gl_accounts")
