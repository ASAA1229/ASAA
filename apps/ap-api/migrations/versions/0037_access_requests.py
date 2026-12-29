"""Additive: sign-in access requests (joiner automation) and the company e-mail domain setting, which starts switched off."""
from alembic import op
import sqlalchemy as sa

revision = "0037_access_requests"
down_revision = "0036_employee_time_zone"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "identity_access_requests",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("organization_id", sa.String(128), nullable=False),
        sa.Column("employee_id", sa.String(36), sa.ForeignKey("hr_employees.id"), nullable=False),
        sa.Column("email", sa.String(320), nullable=False),
        sa.Column("role_key", sa.String(40), nullable=False),
        sa.Column("status", sa.String(24), nullable=False),
        sa.Column("note", sa.String(300)),
        sa.Column("requested_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("requested_by", sa.String(128), nullable=False),
        sa.Column("reviewed_at", sa.DateTime(timezone=True)),
        sa.Column("reviewed_by", sa.String(128)),
        sa.Column("review_reason", sa.String(500)),
        sa.Column("invitation_id", sa.String(128)),
        sa.Column("invitation_expires_at", sa.DateTime(timezone=True)),
        sa.Column("subject", sa.String(128)),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
    )
    op.create_index("ix_identity_access_org_status", "identity_access_requests", ["organization_id", "status"])
    op.create_index("ix_identity_access_org_employee", "identity_access_requests", ["organization_id", "employee_id"])
    op.create_table(
        "organization_email_settings",
        sa.Column("organization_id", sa.String(128), primary_key=True),
        sa.Column("domain", sa.String(253)),
        sa.Column("address_format", sa.String(24), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_by", sa.String(128), nullable=False),
    )


def downgrade():
    op.drop_table("organization_email_settings")
    op.drop_index("ix_identity_access_org_employee", table_name="identity_access_requests")
    op.drop_index("ix_identity_access_org_status", table_name="identity_access_requests")
    op.drop_table("identity_access_requests")
