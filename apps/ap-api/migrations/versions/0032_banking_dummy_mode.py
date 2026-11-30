"""Additive: banking settings and dummy-mode payment instructions."""
from alembic import op
import sqlalchemy as sa

revision = "0032_banking_dummy_mode"
down_revision = "0031_authorization_scope_mode"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "banking_settings",
        sa.Column("organization_id", sa.String(128), primary_key=True),
        sa.Column("emergency_disabled", sa.Boolean, nullable=False),
        sa.Column("transaction_limit", sa.Numeric(18, 2), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_by", sa.String(128), nullable=False),
    )
    op.create_table(
        "banking_payments",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("organization_id", sa.String(128), nullable=False),
        sa.Column("environment", sa.String(12), nullable=False),
        sa.Column("idempotency_key", sa.String(200), nullable=False),
        sa.Column("duplicate_key", sa.String(64), nullable=False),
        sa.Column("source_reference", sa.String(128), nullable=False),
        sa.Column("beneficiary_ref", sa.String(128), nullable=False),
        sa.Column("amount", sa.Numeric(18, 2), nullable=False),
        sa.Column("currency", sa.String(3), nullable=False),
        sa.Column("status", sa.String(24), nullable=False),
        sa.Column("requested_by", sa.String(128), nullable=False),
        sa.Column("approved_by", sa.String(128)),
        sa.Column("provider_reference", sa.String(64)),
        sa.Column("failure_reason", sa.String(300)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("decided_at", sa.DateTime(timezone=True)),
        sa.Column("version", sa.Integer, nullable=False),
        sa.UniqueConstraint("organization_id", "environment", "idempotency_key", name="uq_banking_payment_idem"),
        sa.UniqueConstraint("organization_id", "environment", "duplicate_key", name="uq_banking_payment_duplicate"),
    )
    op.create_index("ix_banking_payments_organization_id", "banking_payments", ["organization_id"])
    op.create_index("ix_banking_payment_org_env_status", "banking_payments", ["organization_id", "environment", "status"])


def downgrade():
    op.drop_table("banking_payments")
    op.drop_table("banking_settings")
