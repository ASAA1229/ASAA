"""Additive: projects under engagements and time-to-invoice billing runs."""
from alembic import op
import sqlalchemy as sa

revision = "0033_projects_time_billing"
down_revision = "0032_banking_dummy_mode"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "dlv_projects",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("organization_id", sa.String(128), nullable=False),
        sa.Column("code", sa.String(40), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("engagement_id", sa.String(36), sa.ForeignKey("dlv_engagements.id"), nullable=False),
        sa.Column("manager_subject", sa.String(128), nullable=False),
        sa.Column("currency", sa.String(3), nullable=False),
        sa.Column("hourly_rate", sa.Numeric(18, 2)),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("created_by", sa.String(128), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("organization_id", "code", name="uq_dlv_project_org_code"),
    )
    op.create_index("ix_dlv_projects_organization_id", "dlv_projects", ["organization_id"])
    op.create_index("ix_dlv_project_org_engagement", "dlv_projects", ["organization_id", "engagement_id"])
    op.create_table(
        "dlv_project_billing_runs",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("organization_id", sa.String(128), nullable=False),
        sa.Column("project_id", sa.String(36), sa.ForeignKey("dlv_projects.id"), nullable=False),
        sa.Column("invoice_id", sa.String(36), sa.ForeignKey("ar_invoices.id")),
        sa.Column("period_start", sa.Date, nullable=False),
        sa.Column("period_end", sa.Date, nullable=False),
        sa.Column("hours", sa.Numeric(12, 2), nullable=False),
        sa.Column("hourly_rate", sa.Numeric(18, 2), nullable=False),
        sa.Column("amount", sa.Numeric(18, 2), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("requested_by", sa.String(128), nullable=False),
        sa.Column("reviewed_by", sa.String(128)),
        sa.Column("reviewed_at", sa.DateTime(timezone=True)),
        sa.Column("review_reason", sa.String(500)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_dlv_project_billing_runs_organization_id", "dlv_project_billing_runs", ["organization_id"])
    op.create_index("ix_dlv_billing_org_project", "dlv_project_billing_runs", ["organization_id", "project_id"])
    op.create_table(
        "dlv_project_billed_entries",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("organization_id", sa.String(128), nullable=False),
        sa.Column("billing_run_id", sa.String(36), sa.ForeignKey("dlv_project_billing_runs.id", ondelete="CASCADE"), nullable=False),
        sa.Column("time_entry_id", sa.String(36), sa.ForeignKey("work_time_entries.id"), nullable=False),
        sa.UniqueConstraint("time_entry_id", name="uq_dlv_project_billed_entries_time_entry_id"),
    )
    op.create_index("ix_dlv_project_billed_entries_organization_id", "dlv_project_billed_entries", ["organization_id"])
    op.create_index("ix_dlv_project_billed_entries_billing_run_id", "dlv_project_billed_entries", ["billing_run_id"])


def downgrade():
    op.drop_table("dlv_project_billed_entries")
    op.drop_table("dlv_project_billing_runs")
    op.drop_table("dlv_projects")
