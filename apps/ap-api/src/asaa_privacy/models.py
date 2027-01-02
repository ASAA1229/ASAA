import uuid
from datetime import datetime, timezone

from sqlalchemy import JSON, DateTime, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from asaa_ap.database import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def new_id() -> str:
    return str(uuid.uuid4())


class PrivacyNotice(Base):
    """One version of the organization's privacy notice: Draft -> Published -> Superseded. A published text never changes."""
    __tablename__ = "privacy_notices"
    __table_args__ = (UniqueConstraint("organization_id", "number", name="uq_privacy_notice_org_number"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    organization_id: Mapped[str] = mapped_column(String(128), nullable=False)
    number: Mapped[int] = mapped_column(Integer, nullable=False)  # a draft already has the number it will be published under, so there is one draft at most
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="Draft")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)
    updated_by: Mapped[str] = mapped_column(String(128), nullable=False)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    published_by: Mapped[str | None] = mapped_column(String(128))
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    __mapper_args__ = {"version_id_col": version}


class PrivacyNoticeAcceptance(Base):
    """Who confirmed having read which version, and when."""
    __tablename__ = "privacy_notice_acceptances"
    __table_args__ = (UniqueConstraint("organization_id", "notice_id", "subject", name="uq_privacy_acceptance_notice_subject"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    organization_id: Mapped[str] = mapped_column(String(128), nullable=False)
    notice_id: Mapped[str] = mapped_column(ForeignKey("privacy_notices.id"), nullable=False)
    notice_number: Mapped[int] = mapped_column(Integer, nullable=False)
    subject: Mapped[str] = mapped_column(String(128), nullable=False)
    accepted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class RetentionPeriod(Base):
    """How long the organization keeps one kind of record after a person has left. No row, or no months, means nothing is deleted."""
    __tablename__ = "privacy_retention_periods"
    organization_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    category: Mapped[str] = mapped_column(String(32), primary_key=True)
    keep_months: Mapped[int | None] = mapped_column(Integer)
    basis: Mapped[str | None] = mapped_column(String(500))  # the organization's own reason
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)
    updated_by: Mapped[str] = mapped_column(String(128), nullable=False)


class PrivacyRequest(Base):
    """A request about one person's data. access and correction: Open -> Completed or Declined.
    erasure: Open (asked by the person) -> Pending Approval -> Completed or Rejected; Declined when it is not sent for approval."""
    __tablename__ = "privacy_requests"
    __table_args__ = (Index("ix_privacy_request_org_status", "organization_id", "status"), Index("ix_privacy_request_org_employee", "organization_id", "employee_id"))
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    organization_id: Mapped[str] = mapped_column(String(128), nullable=False)
    employee_id: Mapped[str] = mapped_column(ForeignKey("hr_employees.id"), nullable=False)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False)
    details: Mapped[str | None] = mapped_column(String(2000))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    created_by: Mapped[str] = mapped_column(String(128), nullable=False)
    submitted_by: Mapped[str | None] = mapped_column(String(128))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    decided_by: Mapped[str | None] = mapped_column(String(128))
    answer: Mapped[str | None] = mapped_column(String(1000))
    outcome: Mapped[list | None] = mapped_column(JSON)  # erasure: what was deleted, made anonymous and kept, and why
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    __mapper_args__ = {"version_id_col": version}


class LegalHold(Base):
    """While a hold is active nothing about the person can be erased."""
    __tablename__ = "privacy_legal_holds"
    __table_args__ = (Index("ix_privacy_hold_org_employee", "organization_id", "employee_id"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    organization_id: Mapped[str] = mapped_column(String(128), nullable=False)
    employee_id: Mapped[str] = mapped_column(ForeignKey("hr_employees.id"), nullable=False)
    reason: Mapped[str] = mapped_column(String(1000), nullable=False)
    placed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    placed_by: Mapped[str] = mapped_column(String(128), nullable=False)
    released_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    released_by: Mapped[str | None] = mapped_column(String(128))
    release_reason: Mapped[str | None] = mapped_column(String(1000))
