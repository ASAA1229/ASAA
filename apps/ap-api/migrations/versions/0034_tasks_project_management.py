"""Additive: project dates/priority/archive, members, tasks with dependencies, comments and attachment metadata."""
from alembic import op
import sqlalchemy as sa

revision = "0034_tasks_project_management"
down_revision = "0033_projects_time_billing"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("dlv_projects") as batch:
        batch.add_column(sa.Column("description", sa.String(2000)))
        batch.add_column(sa.Column("priority", sa.String(10), nullable=False, server_default="Medium"))
        batch.add_column(sa.Column("start_date", sa.Date))
        batch.add_column(sa.Column("due_date", sa.Date))
        batch.add_column(sa.Column("archived", sa.Boolean, nullable=False, server_default=sa.false()))
        batch.add_column(sa.Column("budget_amount", sa.Numeric(18, 2)))
    op.create_table(
        "dlv_project_members",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("organization_id", sa.String(128), nullable=False),
        sa.Column("project_id", sa.String(36), sa.ForeignKey("dlv_projects.id", ondelete="CASCADE"), nullable=False),
        sa.Column("subject", sa.String(128), nullable=False),
        sa.Column("role", sa.String(60), nullable=False),
        sa.Column("added_by", sa.String(128), nullable=False),
        sa.Column("added_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("project_id", "subject", name="uq_dlv_project_member"),
    )
    op.create_index("ix_dlv_project_members_organization_id", "dlv_project_members", ["organization_id"])
    op.create_index("ix_dlv_project_members_project_id", "dlv_project_members", ["project_id"])
    op.create_table(
        "dlv_tasks",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("organization_id", sa.String(128), nullable=False),
        sa.Column("project_id", sa.String(36), sa.ForeignKey("dlv_projects.id"), nullable=False),
        sa.Column("parent_task_id", sa.String(36), sa.ForeignKey("dlv_tasks.id")),
        sa.Column("code", sa.String(40), nullable=False),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("description", sa.String(4000)),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("priority", sa.String(10), nullable=False),
        sa.Column("assignee_subject", sa.String(128)),
        sa.Column("team_unit_id", sa.String(36), sa.ForeignKey("organization_units.id")),
        sa.Column("due_date", sa.Date),
        sa.Column("estimated_hours", sa.Numeric(9, 2)),
        sa.Column("completed_at", sa.DateTime(timezone=True)),
        sa.Column("created_by", sa.String(128), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("project_id", "code", name="uq_dlv_task_project_code"),
    )
    op.create_index("ix_dlv_tasks_organization_id", "dlv_tasks", ["organization_id"])
    op.create_index("ix_dlv_task_org_assignee_status", "dlv_tasks", ["organization_id", "assignee_subject", "status"])
    op.create_index("ix_dlv_task_org_project", "dlv_tasks", ["organization_id", "project_id"])
    op.create_table(
        "dlv_task_dependencies",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("organization_id", sa.String(128), nullable=False),
        sa.Column("task_id", sa.String(36), sa.ForeignKey("dlv_tasks.id", ondelete="CASCADE"), nullable=False),
        sa.Column("depends_on_task_id", sa.String(36), sa.ForeignKey("dlv_tasks.id", ondelete="CASCADE"), nullable=False),
        sa.UniqueConstraint("task_id", "depends_on_task_id", name="uq_dlv_task_dependency"),
    )
    op.create_index("ix_dlv_task_dependencies_organization_id", "dlv_task_dependencies", ["organization_id"])
    op.create_index("ix_dlv_task_dependencies_task_id", "dlv_task_dependencies", ["task_id"])
    op.create_index("ix_dlv_task_dependencies_depends_on_task_id", "dlv_task_dependencies", ["depends_on_task_id"])
    op.create_table(
        "dlv_task_comments",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("organization_id", sa.String(128), nullable=False),
        sa.Column("task_id", sa.String(36), sa.ForeignKey("dlv_tasks.id", ondelete="CASCADE"), nullable=False),
        sa.Column("author_subject", sa.String(128), nullable=False),
        sa.Column("body", sa.String(4000), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_dlv_task_comments_organization_id", "dlv_task_comments", ["organization_id"])
    op.create_index("ix_dlv_task_comments_task_id", "dlv_task_comments", ["task_id"])
    op.create_table(
        "dlv_attachments",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("organization_id", sa.String(128), nullable=False),
        sa.Column("entity_type", sa.String(16), nullable=False),
        sa.Column("entity_id", sa.String(36), nullable=False),
        sa.Column("file_name", sa.String(200), nullable=False),
        sa.Column("storage_reference", sa.String(500), nullable=False),
        sa.Column("content_type", sa.String(120)),
        sa.Column("size_bytes", sa.Integer),
        sa.Column("uploaded_by", sa.String(128), nullable=False),
        sa.Column("uploaded_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_dlv_attachments_organization_id", "dlv_attachments", ["organization_id"])
    op.create_index("ix_dlv_attachment_entity", "dlv_attachments", ["organization_id", "entity_type", "entity_id"])


def downgrade():
    op.drop_table("dlv_attachments")
    op.drop_table("dlv_task_comments")
    op.drop_table("dlv_task_dependencies")
    op.drop_table("dlv_tasks")
    op.drop_table("dlv_project_members")
    with op.batch_alter_table("dlv_projects") as batch:
        batch.drop_column("budget_amount")
        batch.drop_column("archived")
        batch.drop_column("due_date")
        batch.drop_column("start_date")
        batch.drop_column("priority")
        batch.drop_column("description")
