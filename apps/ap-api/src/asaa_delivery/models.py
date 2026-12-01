import uuid
from datetime import date, datetime, timezone
from decimal import Decimal

from sqlalchemy import Boolean, Date, DateTime, ForeignKey, Index, Numeric, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from asaa_ap.database import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _id() -> str:
    return str(uuid.uuid4())


class ServiceDefinition(Base):
    __tablename__ = "dlv_services"
    __table_args__ = (UniqueConstraint("organization_id", "code", name="uq_dlv_service_org_code"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_id)
    organization_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    code: Mapped[str] = mapped_column(String(40), nullable=False)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    owner_subject: Mapped[str | None] = mapped_column(String(128))
    service_tier: Mapped[str | None] = mapped_column(String(60))
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="Draft")
    created_by: Mapped[str] = mapped_column(String(128), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    reviewed_by: Mapped[str | None] = mapped_column(String(128))
    review_reason: Mapped[str | None] = mapped_column(String(500))


class Engagement(Base):
    __tablename__ = "dlv_engagements"
    __table_args__ = (UniqueConstraint("organization_id", "code", name="uq_dlv_engagement_org_code"),
                      Index("ix_dlv_engagement_org_status", "organization_id", "status"))
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_id)
    organization_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    code: Mapped[str] = mapped_column(String(40), nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    customer_id: Mapped[str] = mapped_column(ForeignKey("ar_customers.id"), nullable=False)
    service_id: Mapped[str | None] = mapped_column(ForeignKey("dlv_services.id"))
    sow_reference: Mapped[str | None] = mapped_column(String(160))
    project_reference: Mapped[str | None] = mapped_column(String(160))
    owner_subject: Mapped[str] = mapped_column(String(128), nullable=False)
    start_date: Mapped[date] = mapped_column(Date, nullable=False)
    end_date: Mapped[date | None] = mapped_column(Date)
    currency: Mapped[str | None] = mapped_column(String(3))
    budget_amount: Mapped[Decimal | None] = mapped_column(Numeric(18, 2))
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="Draft")
    created_by: Mapped[str] = mapped_column(String(128), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class Milestone(Base):
    __tablename__ = "dlv_milestones"
    __table_args__ = (Index("ix_dlv_milestone_org_engagement", "organization_id", "engagement_id"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_id)
    organization_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    engagement_id: Mapped[str] = mapped_column(ForeignKey("dlv_engagements.id", ondelete="CASCADE"), nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    deliverable: Mapped[str | None] = mapped_column(String(1000))
    due_date: Mapped[date] = mapped_column(Date, nullable=False)
    billable_amount: Mapped[Decimal | None] = mapped_column(Numeric(18, 2))
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="Planned")
    delivered_by: Mapped[str | None] = mapped_column(String(128))
    delivered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    delivery_evidence: Mapped[str | None] = mapped_column(String(500))
    accepted_by: Mapped[str | None] = mapped_column(String(128))
    accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    client_acceptance_reference: Mapped[str | None] = mapped_column(String(300))
    invoice_id: Mapped[str | None] = mapped_column(ForeignKey("ar_invoices.id"))
    created_by: Mapped[str] = mapped_column(String(128), nullable=False)


class WorkOrder(Base):
    __tablename__ = "dlv_work_orders"
    __table_args__ = (Index("ix_dlv_work_order_org_status", "organization_id", "status"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_id)
    organization_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    engagement_id: Mapped[str | None] = mapped_column(ForeignKey("dlv_engagements.id"))
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    priority: Mapped[str] = mapped_column(String(12), nullable=False, default="Normal")
    due_date: Mapped[date | None] = mapped_column(Date)
    assignee_employee_id: Mapped[str | None] = mapped_column(ForeignKey("hr_employees.id"))
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="Open")
    completion_evidence: Mapped[str | None] = mapped_column(String(1000))
    completed_by: Mapped[str | None] = mapped_column(String(128))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    verified_by: Mapped[str | None] = mapped_column(String(128))
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[str] = mapped_column(String(128), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class Project(Base):
    """A billable project delivered under an engagement. Time entries whose project_reference equals the project code are billed at hourly_rate."""
    __tablename__ = "dlv_projects"
    __table_args__ = (UniqueConstraint("organization_id", "code", name="uq_dlv_project_org_code"),
                      Index("ix_dlv_project_org_engagement", "organization_id", "engagement_id"))
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_id)
    organization_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    code: Mapped[str] = mapped_column(String(40), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    engagement_id: Mapped[str] = mapped_column(ForeignKey("dlv_engagements.id"), nullable=False)
    manager_subject: Mapped[str] = mapped_column(String(128), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    hourly_rate: Mapped[Decimal | None] = mapped_column(Numeric(18, 2))
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="Draft")
    description: Mapped[str | None] = mapped_column(String(2000))
    priority: Mapped[str] = mapped_column(String(10), nullable=False, default="Medium")
    start_date: Mapped[date | None] = mapped_column(Date)
    due_date: Mapped[date | None] = mapped_column(Date)
    archived: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    budget_amount: Mapped[Decimal | None] = mapped_column(Numeric(18, 2))
    created_by: Mapped[str] = mapped_column(String(128), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class ProjectBillingRun(Base):
    """Draft receivables invoice generated from approved billable time. Maker-checker: approved by someone other than the maker; rejection voids the draft and releases the time."""
    __tablename__ = "dlv_project_billing_runs"
    __table_args__ = (Index("ix_dlv_billing_org_project", "organization_id", "project_id"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_id)
    organization_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("dlv_projects.id"), nullable=False)
    invoice_id: Mapped[str | None] = mapped_column(ForeignKey("ar_invoices.id"))
    period_start: Mapped[date] = mapped_column(Date, nullable=False)
    period_end: Mapped[date] = mapped_column(Date, nullable=False)
    hours: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    hourly_rate: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="Pending Approval")
    requested_by: Mapped[str] = mapped_column(String(128), nullable=False)
    reviewed_by: Mapped[str | None] = mapped_column(String(128))
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    review_reason: Mapped[str | None] = mapped_column(String(500))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class ProjectBilledEntry(Base):
    """A time entry can be billed once: the unique constraint on time_entry_id prevents double billing."""
    __tablename__ = "dlv_project_billed_entries"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_id)
    organization_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    billing_run_id: Mapped[str] = mapped_column(ForeignKey("dlv_project_billing_runs.id", ondelete="CASCADE"), nullable=False, index=True)
    time_entry_id: Mapped[str] = mapped_column(ForeignKey("work_time_entries.id"), nullable=False, unique=True)


class ProjectMember(Base):
    __tablename__ = "dlv_project_members"
    __table_args__ = (UniqueConstraint("project_id", "subject", name="uq_dlv_project_member"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_id)
    organization_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("dlv_projects.id", ondelete="CASCADE"), nullable=False, index=True)
    subject: Mapped[str] = mapped_column(String(128), nullable=False)
    role: Mapped[str] = mapped_column(String(60), nullable=False, default="Member")
    added_by: Mapped[str] = mapped_column(String(128), nullable=False)
    added_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class Task(Base):
    """A project task. Statuses: Pending, In Progress, Completed, Cancelled; Overdue is derived (open and past due), never stored.
    Time entries whose project_reference is the project code and task_reference is the task code roll up as actual effort."""
    __tablename__ = "dlv_tasks"
    __table_args__ = (UniqueConstraint("project_id", "code", name="uq_dlv_task_project_code"),
                      Index("ix_dlv_task_org_assignee_status", "organization_id", "assignee_subject", "status"),
                      Index("ix_dlv_task_org_project", "organization_id", "project_id"))
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_id)
    organization_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("dlv_projects.id"), nullable=False)
    parent_task_id: Mapped[str | None] = mapped_column(ForeignKey("dlv_tasks.id"))
    code: Mapped[str] = mapped_column(String(40), nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str | None] = mapped_column(String(4000))
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="Pending")
    priority: Mapped[str] = mapped_column(String(10), nullable=False, default="Medium")
    assignee_subject: Mapped[str | None] = mapped_column(String(128))
    team_unit_id: Mapped[str | None] = mapped_column(ForeignKey("organization_units.id"))
    due_date: Mapped[date | None] = mapped_column(Date)
    estimated_hours: Mapped[Decimal | None] = mapped_column(Numeric(9, 2))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[str] = mapped_column(String(128), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)


class TaskDependency(Base):
    """task_id cannot start until depends_on_task_id is Completed. Cycles are rejected at insert time."""
    __tablename__ = "dlv_task_dependencies"
    __table_args__ = (UniqueConstraint("task_id", "depends_on_task_id", name="uq_dlv_task_dependency"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_id)
    organization_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    task_id: Mapped[str] = mapped_column(ForeignKey("dlv_tasks.id", ondelete="CASCADE"), nullable=False, index=True)
    depends_on_task_id: Mapped[str] = mapped_column(ForeignKey("dlv_tasks.id", ondelete="CASCADE"), nullable=False, index=True)


class TaskComment(Base):
    __tablename__ = "dlv_task_comments"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_id)
    organization_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    task_id: Mapped[str] = mapped_column(ForeignKey("dlv_tasks.id", ondelete="CASCADE"), nullable=False, index=True)
    author_subject: Mapped[str] = mapped_column(String(128), nullable=False)
    body: Mapped[str] = mapped_column(String(4000), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class Attachment(Base):
    """Attachment metadata for a project or task. The file itself lives in private object storage; only a private-object:// key is stored."""
    __tablename__ = "dlv_attachments"
    __table_args__ = (Index("ix_dlv_attachment_entity", "organization_id", "entity_type", "entity_id"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_id)
    organization_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    entity_type: Mapped[str] = mapped_column(String(16), nullable=False)
    entity_id: Mapped[str] = mapped_column(String(36), nullable=False)
    file_name: Mapped[str] = mapped_column(String(200), nullable=False)
    storage_reference: Mapped[str] = mapped_column(String(500), nullable=False)
    content_type: Mapped[str | None] = mapped_column(String(120))
    size_bytes: Mapped[int | None] = mapped_column()
    uploaded_by: Mapped[str] = mapped_column(String(128), nullable=False)
    uploaded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
