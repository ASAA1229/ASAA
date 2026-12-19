"""General ledger: chart of accounts, accounting periods, double-entry journals and their lines.

No account, period or posting rule is seeded: the organization enters its own chart of accounts and periods."""
import uuid
from datetime import date, datetime, timezone
from decimal import Decimal

from sqlalchemy import Boolean, CheckConstraint, Date, DateTime, ForeignKey, Index, Integer, Numeric, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from asaa_ap.database import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def new_id() -> str:
    return str(uuid.uuid4())


ACCOUNT_TYPES = ("asset", "liability", "equity", "income", "expense")
DEBIT_NORMAL = frozenset({"asset", "expense"})


class GLAccount(Base):
    __tablename__ = "gl_accounts"
    __table_args__ = (UniqueConstraint("organization_id", "code", name="uq_gl_account_org_code"),
                      CheckConstraint("account_type in ('asset','liability','equity','income','expense')", name="ck_gl_account_type"))
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    organization_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    code: Mapped[str] = mapped_column(String(32), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    account_type: Mapped[str] = mapped_column(String(16), nullable=False)
    parent_id: Mapped[str | None] = mapped_column(ForeignKey("gl_accounts.id"))
    is_postable: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)  # header (summary) accounts take no postings
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    description: Mapped[str | None] = mapped_column(String(500))
    created_by: Mapped[str] = mapped_column(String(128), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    __mapper_args__ = {"version_id_col": version}


class GLPeriod(Base):
    __tablename__ = "gl_periods"
    __table_args__ = (UniqueConstraint("organization_id", "code", name="uq_gl_period_org_code"),
                      CheckConstraint("end_date >= start_date", name="ck_gl_period_dates"))
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    organization_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    code: Mapped[str] = mapped_column(String(32), nullable=False)
    start_date: Mapped[date] = mapped_column(Date, nullable=False)
    end_date: Mapped[date] = mapped_column(Date, nullable=False)
    status: Mapped[str] = mapped_column(String(12), nullable=False, default="Open")  # Open | Closed
    created_by: Mapped[str] = mapped_column(String(128), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    closed_by: Mapped[str | None] = mapped_column(String(128))
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    reopened_by: Mapped[str | None] = mapped_column(String(128))
    reopen_reason: Mapped[str | None] = mapped_column(String(500))
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    __mapper_args__ = {"version_id_col": version}


class GLJournal(Base):
    """A journal entry. Draft entries may be edited or cancelled; a Posted entry is immutable and is only ever undone by a reversing entry."""
    __tablename__ = "gl_journals"
    __table_args__ = (UniqueConstraint("organization_id", "journal_number", name="uq_gl_journal_number"),
                      UniqueConstraint("organization_id", "idempotency_key", name="uq_gl_journal_idem"),
                      Index("ix_gl_journal_org_status_date", "organization_id", "status", "entry_date"))
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    organization_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    journal_number: Mapped[str] = mapped_column(String(40), nullable=False)
    idempotency_key: Mapped[str | None] = mapped_column(String(200))
    entry_date: Mapped[date] = mapped_column(Date, nullable=False)
    period_id: Mapped[str | None] = mapped_column(ForeignKey("gl_periods.id"))  # set when posted
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    description: Mapped[str] = mapped_column(String(500), nullable=False)
    source_type: Mapped[str] = mapped_column(String(24), nullable=False, default="manual")
    source_reference: Mapped[str | None] = mapped_column(String(128))
    status: Mapped[str] = mapped_column(String(12), nullable=False, default="Draft")  # Draft | Posted | Cancelled
    total: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)  # sum of debits (= sum of credits)
    created_by: Mapped[str] = mapped_column(String(128), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    posted_by: Mapped[str | None] = mapped_column(String(128))
    posted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cancelled_by: Mapped[str | None] = mapped_column(String(128))
    reversal_of_id: Mapped[str | None] = mapped_column(String(36), index=True)
    reversed_by_id: Mapped[str | None] = mapped_column(String(36))
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    lines: Mapped[list["GLJournalLine"]] = relationship(back_populates="journal", cascade="all, delete-orphan", order_by="GLJournalLine.line_no")
    __mapper_args__ = {"version_id_col": version}


class GLJournalLine(Base):
    __tablename__ = "gl_journal_lines"
    __table_args__ = (CheckConstraint("debit >= 0 and credit >= 0 and (debit = 0 or credit = 0) and (debit > 0 or credit > 0)",
                                      name="ck_gl_line_one_side"),
                      Index("ix_gl_line_org_account", "organization_id", "account_id"))
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    organization_id: Mapped[str] = mapped_column(String(128), nullable=False)
    journal_id: Mapped[str] = mapped_column(ForeignKey("gl_journals.id", ondelete="CASCADE"), nullable=False, index=True)
    line_no: Mapped[int] = mapped_column(Integer, nullable=False)
    account_id: Mapped[str] = mapped_column(ForeignKey("gl_accounts.id"), nullable=False)
    debit: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False, default=Decimal("0"))
    credit: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False, default=Decimal("0"))
    description: Mapped[str | None] = mapped_column(String(300))
    cost_center: Mapped[str | None] = mapped_column(String(64))
    project_code: Mapped[str | None] = mapped_column(String(64))
    journal: Mapped[GLJournal] = relationship(back_populates="lines")
