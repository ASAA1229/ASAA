import uuid
from datetime import datetime, timezone

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, Integer, JSON, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from asaa_ap.database import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class IdentitySubjectLink(Base):
    """Authoritative mapping between an employee record and the identity-provider subject."""
    __tablename__ = "identity_subject_links"
    __table_args__ = (
        UniqueConstraint("organization_id", "employee_id", name="uq_identity_link_org_employee"),
        UniqueConstraint("organization_id", "subject", name="uq_identity_link_org_subject"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    organization_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    employee_id: Mapped[str] = mapped_column(ForeignKey("hr_employees.id"), nullable=False)
    subject: Mapped[str] = mapped_column(String(128), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    created_by: Mapped[str] = mapped_column(String(128), nullable=False)


class IdentityAdoptionRequest(Base):
    """Maker-checker record for adopting a pre-existing (manually created) provider account for an employee. Never automatic."""
    __tablename__ = "identity_adoption_requests"
    __table_args__ = (Index("ix_identity_adoption_org_status", "organization_id", "status"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    organization_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    employee_id: Mapped[str] = mapped_column(ForeignKey("hr_employees.id"), nullable=False)
    subject: Mapped[str] = mapped_column(String(128), nullable=False)
    provider_username: Mapped[str] = mapped_column(String(128), nullable=False)
    reason: Mapped[str] = mapped_column(String(500), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="Pending")  # Pending|Approved|Rejected|Failed
    requested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    requested_by: Mapped[str] = mapped_column(String(128), nullable=False)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    reviewed_by: Mapped[str | None] = mapped_column(String(128))
    review_reason: Mapped[str | None] = mapped_column(String(500))
    result: Mapped[str | None] = mapped_column(String(300))


class IdentitySyncJob(Base):
    """Transactional-outbox row. Level-triggered: the desired state is recomputed when the job runs."""
    __tablename__ = "identity_sync_jobs"
    __table_args__ = (
        UniqueConstraint("organization_id", "idempotency_key", name="uq_identity_job_idempotency"),
        Index("ix_identity_job_due", "organization_id", "status", "next_attempt_at"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    organization_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    subject: Mapped[str] = mapped_column(String(128), nullable=False)
    operation: Mapped[str] = mapped_column(String(24), nullable=False)  # joiner | mover | leaver
    reason: Mapped[str] = mapped_column(String(64), nullable=False, default="lifecycle")
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="Pending")  # Pending|Succeeded|DeadLetter
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=5)
    next_attempt_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    last_error: Mapped[str | None] = mapped_column(String(300))
    idempotency_key: Mapped[str] = mapped_column(String(200), nullable=False)
    detail: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    requested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    requested_by: Mapped[str] = mapped_column(String(128), nullable=False)


class AccessRequest(Base):
    """Sign-in access for one employee: who asked, who approved, and how far the invitation got.
    Pending Approval -> Approved -> Invited -> Active -> Removing -> Removed. Also Rejected, Cancelled, Expired, Failed and Replaced (a newer role took over)."""
    __tablename__ = "identity_access_requests"
    __table_args__ = (
        Index("ix_identity_access_org_status", "organization_id", "status"),
        Index("ix_identity_access_org_employee", "organization_id", "employee_id"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    organization_id: Mapped[str] = mapped_column(String(128), nullable=False)
    employee_id: Mapped[str] = mapped_column(ForeignKey("hr_employees.id"), nullable=False)
    email: Mapped[str] = mapped_column(String(320), nullable=False)
    role_key: Mapped[str] = mapped_column(String(40), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False)
    note: Mapped[str | None] = mapped_column(String(300))  # what a person has to do or know next
    requested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    requested_by: Mapped[str] = mapped_column(String(128), nullable=False)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    reviewed_by: Mapped[str | None] = mapped_column(String(128))
    review_reason: Mapped[str | None] = mapped_column(String(500))
    invitation_id: Mapped[str | None] = mapped_column(String(128))
    invitation_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    subject: Mapped[str | None] = mapped_column(String(128))
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    __mapper_args__ = {"version_id_col": version}


class EmailDomainSettings(Base):
    """The company e-mail domain. Off until the organization owns a domain and turns it on."""
    __tablename__ = "organization_email_settings"
    organization_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    domain: Mapped[str | None] = mapped_column(String(253))
    address_format: Mapped[str] = mapped_column(String(24), nullable=False, default="first.last")
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)
    updated_by: Mapped[str] = mapped_column(String(128), nullable=False)
