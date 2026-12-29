"""Additive: the time zone an employee works in. Empty means the organization's time zone, so existing records keep their behaviour."""
from alembic import op
import sqlalchemy as sa

revision = "0036_employee_time_zone"
down_revision = "0035_general_ledger"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("hr_employees") as batch:
        batch.add_column(sa.Column("time_zone", sa.String(80)))


def downgrade():
    with op.batch_alter_table("hr_employees") as batch:
        batch.drop_column("time_zone")
