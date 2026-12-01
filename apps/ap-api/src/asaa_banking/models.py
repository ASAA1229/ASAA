import uuid
from datetime import datetime, timezone
from decimal import Decimal

from sqlalchemy import Boolean, DateTime, Index, Integer, Numeric, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from asaa_ap.database import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class BankingSettings(Base):
    __tablename__ = "banking_settings"
    organization_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    emergency_disabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    transaction_limit: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False, default=Decimal("100000.00"))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_by: Mapped[str] = mapped_column(String(128), nullable=False)


class BankPayment(Base):
    """A payment instruction. Environment is always `dummy` in this release; dummy and real rows are never mixed."""
    __tablename__ = "banking_payments"
    __table_args__ = (UniqueConstraint("organization_id", "environment", "idempotency_key", name="uq_banking_payment_idem"),
                      UniqueConstraint("organization_id", "environment", "duplicate_key", name="uq_banking_payment_duplicate"),
                      Index("ix_banking_payment_org_env_status", "organization_id", "environment", "status"))
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    organization_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    environment: Mapped[str] = mapped_column(String(12), nullable=False, default="dummy")
    idempotency_key: Mapped[str] = mapped_column(String(200), nullable=False)
    duplicate_key: Mapped[str] = mapped_column(String(64), nullable=False)  # hash of beneficiary, currency, amount and source reference
    source_reference: Mapped[str] = mapped_column(String(128), nullable=False)  # e.g. supplier invoice number
    beneficiary_ref: Mapped[str] = mapped_column(String(128), nullable=False)  # opaque reference, never an account number
    amount: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="PendingApproval")  # PendingApproval | Submitted | Rejected | Failed
    requested_by: Mapped[str] = mapped_column(String(128), nullable=False)
    approved_by: Mapped[str | None] = mapped_column(String(128))
    provider_reference: Mapped[str | None] = mapped_column(String(64))
    failure_reason: Mapped[str | None] = mapped_column(String(300))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    __mapper_args__ = {"version_id_col": version}
