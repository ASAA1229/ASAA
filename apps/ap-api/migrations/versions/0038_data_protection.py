"""Additive: privacy notice and its acceptances, retention periods, personal-data requests and legal holds. Five new tables, nothing existing changes."""
from alembic import op
import sqlalchemy as sa

revision = "0038_data_protection"
down_revision = "0037_access_requests"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "privacy_notices",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("organization_id", sa.String(128), nullable=False),
        sa.Column("number", sa.Integer(), nullable=False),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_by", sa.String(128), nullable=False),
        sa.Column("published_at", sa.DateTime(timezone=True)),
        sa.Column("published_by", sa.String(128)),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.UniqueConstraint("organization_id", "number", name="uq_privacy_notice_org_number"),
    )
    op.create_table(
        "privacy_notice_acceptances",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("organization_id", sa.String(128), nullable=False),
        sa.Column("notice_id", sa.String(36), sa.ForeignKey("privacy_notices.id"), nullable=False),
        sa.Column("notice_number", sa.Integer(), nullable=False),
        sa.Column("subject", sa.String(128), nullable=False),
        sa.Column("accepted_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("organization_id", "notice_id", "subject", name="uq_privacy_acceptance_notice_subject"),
    )
    op.create_table(
        "privacy_retention_periods",
        sa.Column("organization_id", sa.String(128), primary_key=True),
        sa.Column("category", sa.String(32), primary_key=True),
        sa.Column("keep_months", sa.Integer()),
        sa.Column("basis", sa.String(500)),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_by", sa.String(128), nullable=False),
    )
    op.create_table(
        "privacy_requests",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("organization_id", sa.String(128), nullable=False),
        sa.Column("employee_id", sa.String(36), sa.ForeignKey("hr_employees.id"), nullable=False),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("status", sa.String(24), nullable=False),
        sa.Column("details", sa.String(2000)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by", sa.String(128), nullable=False),
        sa.Column("submitted_by", sa.String(128)),
        sa.Column("decided_at", sa.DateTime(timezone=True)),
        sa.Column("decided_by", sa.String(128)),
        sa.Column("answer", sa.String(1000)),
        sa.Column("outcome", sa.JSON()),
        sa.Column("version", sa.Integer(), nullable=False),
    )
    op.create_index("ix_privacy_request_org_status", "privacy_requests", ["organization_id", "status"])
    op.create_index("ix_privacy_request_org_employee", "privacy_requests", ["organization_id", "employee_id"])
    op.create_table(
        "privacy_legal_holds",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("organization_id", sa.String(128), nullable=False),
        sa.Column("employee_id", sa.String(36), sa.ForeignKey("hr_employees.id"), nullable=False),
        sa.Column("reason", sa.String(1000), nullable=False),
        sa.Column("placed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("placed_by", sa.String(128), nullable=False),
        sa.Column("released_at", sa.DateTime(timezone=True)),
        sa.Column("released_by", sa.String(128)),
        sa.Column("release_reason", sa.String(1000)),
    )
    op.create_index("ix_privacy_hold_org_employee", "privacy_legal_holds", ["organization_id", "employee_id"])


def downgrade():
    op.drop_index("ix_privacy_hold_org_employee", table_name="privacy_legal_holds")
    op.drop_table("privacy_legal_holds")
    op.drop_index("ix_privacy_request_org_employee", table_name="privacy_requests")
    op.drop_index("ix_privacy_request_org_status", table_name="privacy_requests")
    op.drop_table("privacy_requests")
    op.drop_table("privacy_retention_periods")
    op.drop_table("privacy_notice_acceptances")
    op.drop_table("privacy_notices")
