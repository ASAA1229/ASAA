"""General ledger (double-entry): chart of accounts, accounting periods, journal entries with maker-checker posting, reversals,
period close, trial balance, account ledger and basic financial statements.

Invariants enforced here and by database constraints:
- every journal line is either a debit or a credit (never both, never zero), amounts have two decimal places;
- a journal has at least two lines and its debits equal its credits;
- posting needs an Open period covering the entry date, active postable accounts, and a poster other than the maker;
- a Posted journal is immutable; it is undone only by a reversing journal (itself a Draft that a second person posts);
- a period with Draft journals cannot be closed, and nothing posts into a Closed period.

No chart of accounts, period calendar, tax or posting rule is seeded (pending owner accounting policy); the organization enters its own.
Payables, receivables, expenses and payroll post here through asaa_ledger/posting.py once the organization has chosen its posting accounts.
"""
import secrets
from collections import defaultdict
from datetime import date, datetime, timezone
from decimal import ROUND_HALF_UP, Decimal
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import and_, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from asaa_ap.database import get_db
from asaa_ap.models import AuditEvent
from asaa_ap.security import Principal, require_permission
from asaa_integration.emitter import emit_for_audit
from asaa_ledger.models import ACCOUNT_TYPES, DEBIT_NORMAL, GLAccount, GLJournal, GLJournalLine, GLPeriod

router = APIRouter(prefix="/api/v1/gl", tags=["General Ledger"])
Db = Annotated[Session, Depends(get_db)]
Corr = Annotated[str | None, Header()]
CENT = Decimal("0.01")
ZERO = Decimal("0.00")
SOURCE_TYPES = ("manual", "ap", "ar", "payroll", "banking", "expense", "adjustment", "reversal")


def money(value) -> Decimal:
    return Decimal(str(value if value is not None else 0)).quantize(CENT, rounding=ROUND_HALF_UP)


def now() -> datetime:
    return datetime.now(timezone.utc)


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class AccountCreate(Strict):
    code: str = Field(min_length=1, max_length=32, pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
    name: str = Field(min_length=1, max_length=200)
    account_type: str = Field(pattern="^(" + "|".join(ACCOUNT_TYPES) + ")$")
    parent_id: str | None = None
    is_postable: bool = True
    description: str | None = Field(default=None, max_length=500)


class AccountUpdate(Strict):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    is_active: bool | None = None
    is_postable: bool | None = None
    description: str | None = Field(default=None, max_length=500)


class PeriodCreate(Strict):
    code: str = Field(min_length=1, max_length=32)
    start_date: date
    end_date: date

    @model_validator(mode="after")
    def ordered(self):
        if self.end_date < self.start_date:
            raise ValueError("end_date cannot precede start_date")
        return self


class Reason(Strict):
    reason: str = Field(min_length=3, max_length=500)


class LineIn(Strict):
    account_id: str
    debit: Decimal = Field(default=ZERO, ge=0, max_digits=18, decimal_places=2)
    credit: Decimal = Field(default=ZERO, ge=0, max_digits=18, decimal_places=2)
    description: str | None = Field(default=None, max_length=300)
    cost_center: str | None = Field(default=None, max_length=64)
    project_code: str | None = Field(default=None, max_length=64)

    @model_validator(mode="after")
    def one_side(self):
        if (self.debit > 0) == (self.credit > 0):
            raise ValueError("each line needs exactly one of a positive debit or a positive credit")
        return self


class JournalIn(Strict):
    entry_date: date
    currency: str = Field(pattern="^[A-Z]{3}$")
    description: str = Field(min_length=1, max_length=500)
    source_type: str = Field(default="manual", pattern="^(" + "|".join(t for t in SOURCE_TYPES if t != "reversal") + ")$")
    source_reference: str | None = Field(default=None, max_length=128)
    lines: list[LineIn] = Field(min_length=2, max_length=500)

    @model_validator(mode="after")
    def balanced(self):
        debits, credits = sum((l.debit for l in self.lines), ZERO), sum((l.credit for l in self.lines), ZERO)
        if debits != credits:
            raise ValueError(f"journal is not balanced: debits {debits} != credits {credits}")
        return self


class JournalCreate(JournalIn):
    idempotency_key: str | None = Field(default=None, min_length=1, max_length=200)


class ReversalIn(Strict):
    entry_date: date | None = None  # defaults to the original entry date
    description: str | None = Field(default=None, max_length=500)


def audit(db: Session, principal: Principal, action: str, kind: str, entity_id: str, details: dict, correlation_id: str | None):
    db.add(AuditEvent(organization_id=principal.organization_id, actor_id=principal.subject, action=action, entity_type=kind,
                      entity_id=entity_id, details=details, correlation_id=correlation_id))
    emit_for_audit(db, principal.organization_id, principal.subject, action, entity_id, details, correlation_id)


def commit(db: Session, conflict_code: str):
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail={"code": conflict_code}) from None


def fetch(db: Session, model, row_id: str, org: str, label: str, lock: bool = False):
    stmt = select(model).where(model.id == row_id, model.organization_id == org)
    if model is GLJournal:
        stmt = stmt.options(selectinload(GLJournal.lines))
    row = db.scalar(stmt.with_for_update() if lock else stmt)
    if not row:
        raise HTTPException(status_code=404, detail=f"{label} not found")
    return row


def account_view(a: GLAccount) -> dict:
    return {"id": a.id, "code": a.code, "name": a.name, "account_type": a.account_type, "normal_balance": "debit" if a.account_type in DEBIT_NORMAL else "credit",
            "parent_id": a.parent_id, "is_postable": a.is_postable, "is_active": a.is_active, "description": a.description,
            "created_by": a.created_by, "created_at": a.created_at, "updated_at": a.updated_at}


def period_view(p: GLPeriod) -> dict:
    return {"id": p.id, "code": p.code, "start_date": p.start_date, "end_date": p.end_date, "status": p.status, "created_by": p.created_by,
            "closed_by": p.closed_by, "closed_at": p.closed_at, "reopened_by": p.reopened_by, "reopen_reason": p.reopen_reason}


def journal_view(j: GLJournal) -> dict:
    return {"id": j.id, "journal_number": j.journal_number, "entry_date": j.entry_date, "period_id": j.period_id, "currency": j.currency,
            "description": j.description, "source_type": j.source_type, "source_reference": j.source_reference, "status": j.status,
            "total": str(money(j.total)), "created_by": j.created_by, "created_at": j.created_at, "posted_by": j.posted_by, "posted_at": j.posted_at,
            "reversal_of_id": j.reversal_of_id, "reversed_by_id": j.reversed_by_id,
            "source_event": j.source_event, "source_id": j.source_id, "posting_profile_id": j.posting_profile_id,
            "lines": [{"line_no": l.line_no, "account_id": l.account_id, "debit": str(money(l.debit)), "credit": str(money(l.credit)),
                       "description": l.description, "cost_center": l.cost_center, "project_code": l.project_code} for l in j.lines]}


def _accounts(db: Session, org: str, ids) -> dict[str, GLAccount]:
    found = {a.id: a for a in db.scalars(select(GLAccount).where(GLAccount.organization_id == org, GLAccount.id.in_(set(ids)))).all()}
    missing = sorted(set(ids) - found.keys())
    if missing:
        raise HTTPException(status_code=422, detail={"code": "unknown_account", "account_ids": missing})
    return found


def _check_postable(accounts: dict[str, GLAccount]):
    bad = sorted(a.code for a in accounts.values() if not a.is_active or not a.is_postable)
    if bad:
        raise HTTPException(status_code=409, detail={"code": "account_not_postable", "accounts": bad,
                                                     "message": f"Ledger account {', '.join(bad)} is inactive or is a header account, so nothing can be posted to it."})


def _build_lines(org: str, lines: list[LineIn]) -> list[GLJournalLine]:
    return [GLJournalLine(organization_id=org, line_no=i, account_id=l.account_id, debit=l.debit, credit=l.credit, description=l.description,
                          cost_center=l.cost_center, project_code=l.project_code) for i, l in enumerate(lines, start=1)]


def _has_postings(db: Session, org: str, account_id: str) -> bool:
    return db.scalar(select(func.count()).select_from(GLJournalLine).join(GLJournal, GLJournal.id == GLJournalLine.journal_id)
                     .where(GLJournalLine.organization_id == org, GLJournalLine.account_id == account_id, GLJournal.status == "Posted")) > 0


# ---- chart of accounts ------------------------------------------------------------------------------------------------------

@router.post("/accounts", status_code=201)
def create_account(payload: AccountCreate, db: Db, principal: Annotated[Principal, Depends(require_permission("gl:account:write"))], x_correlation_id: Corr = None):
    org = principal.organization_id
    if payload.parent_id:
        parent = fetch(db, GLAccount, payload.parent_id, org, "Parent account")
        if parent.is_postable:
            raise HTTPException(status_code=409, detail={"code": "parent_must_be_header", "message": "A parent account must be a non-postable header account"})
        if parent.account_type != payload.account_type:
            raise HTTPException(status_code=409, detail={"code": "parent_type_mismatch"})
    row = GLAccount(organization_id=org, code=payload.code, name=payload.name, account_type=payload.account_type, parent_id=payload.parent_id,
                    is_postable=payload.is_postable, description=payload.description, created_by=principal.subject)
    db.add(row)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail={"code": "account_code_exists"}) from None
    audit(db, principal, "gl_account.created", "gl_account", row.id, {"code": row.code, "account_type": row.account_type}, x_correlation_id)
    commit(db, "account_code_exists")
    return account_view(row)


@router.get("/accounts")
def list_accounts(db: Db, principal: Annotated[Principal, Depends(require_permission("gl:account:read"))], account_type: str | None = None,
                  include_inactive: bool = False):
    stmt = select(GLAccount).where(GLAccount.organization_id == principal.organization_id)
    if account_type:
        stmt = stmt.where(GLAccount.account_type == account_type)
    if not include_inactive:
        stmt = stmt.where(GLAccount.is_active.is_(True))
    return [account_view(a) for a in db.scalars(stmt.order_by(GLAccount.code)).all()]


@router.get("/accounts/{account_id}")
def get_account(account_id: str, db: Db, principal: Annotated[Principal, Depends(require_permission("gl:account:read"))]):
    return account_view(fetch(db, GLAccount, account_id, principal.organization_id, "Account"))


@router.patch("/accounts/{account_id}")
def update_account(account_id: str, payload: AccountUpdate, db: Db, principal: Annotated[Principal, Depends(require_permission("gl:account:write"))],
                   x_correlation_id: Corr = None):
    org = principal.organization_id
    row = fetch(db, GLAccount, account_id, org, "Account", lock=True)
    changes = payload.model_dump(exclude_unset=True)
    if changes.get("is_postable") is False and _has_postings(db, org, row.id):
        raise HTTPException(status_code=409, detail={"code": "account_has_postings", "message": "An account with posted lines cannot become a header account"})
    if changes.get("is_postable") is True and db.scalar(select(func.count()).select_from(GLAccount).where(GLAccount.organization_id == org, GLAccount.parent_id == row.id)):
        raise HTTPException(status_code=409, detail={"code": "account_has_children"})
    for key, value in changes.items():
        setattr(row, key, value)
    audit(db, principal, "gl_account.updated", "gl_account", row.id, {"code": row.code, "changed": sorted(changes)}, x_correlation_id)
    commit(db, "account_conflict")
    return account_view(row)


# ---- periods ----------------------------------------------------------------------------------------------------------------

@router.post("/periods", status_code=201)
def create_period(payload: PeriodCreate, db: Db, principal: Annotated[Principal, Depends(require_permission("gl:period:write"))], x_correlation_id: Corr = None):
    org = principal.organization_id
    overlap = db.scalar(select(GLPeriod).where(GLPeriod.organization_id == org, GLPeriod.start_date <= payload.end_date, GLPeriod.end_date >= payload.start_date))
    if overlap:
        raise HTTPException(status_code=409, detail={"code": "period_overlap", "period": overlap.code})
    row = GLPeriod(organization_id=org, code=payload.code, start_date=payload.start_date, end_date=payload.end_date, status="Open", created_by=principal.subject)
    db.add(row)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail={"code": "period_code_exists"}) from None
    audit(db, principal, "gl_period.created", "gl_period", row.id, {"code": row.code, "start_date": str(row.start_date), "end_date": str(row.end_date)}, x_correlation_id)
    commit(db, "period_code_exists")
    return period_view(row)


@router.get("/periods")
def list_periods(db: Db, principal: Annotated[Principal, Depends(require_permission("gl:period:read"))]):
    rows = db.scalars(select(GLPeriod).where(GLPeriod.organization_id == principal.organization_id).order_by(GLPeriod.start_date)).all()
    return [period_view(p) for p in rows]


@router.post("/periods/{period_id}/close")
def close_period(period_id: str, db: Db, principal: Annotated[Principal, Depends(require_permission("gl:period:close"))], x_correlation_id: Corr = None):
    org = principal.organization_id
    row = fetch(db, GLPeriod, period_id, org, "Period", lock=True)
    if row.status != "Open":
        raise HTTPException(status_code=409, detail={"code": "period_not_open"})
    drafts = db.scalar(select(func.count()).select_from(GLJournal).where(GLJournal.organization_id == org, GLJournal.status == "Draft",
                                                                       GLJournal.entry_date >= row.start_date, GLJournal.entry_date <= row.end_date))
    if drafts:
        raise HTTPException(status_code=409, detail={"code": "draft_journals_in_period", "count": drafts,
                                                     "message": "Post or cancel the Draft journals dated in this period before closing it"})
    row.status, row.closed_by, row.closed_at = "Closed", principal.subject, now()
    audit(db, principal, "gl_period.closed", "gl_period", row.id, {"code": row.code}, x_correlation_id)
    commit(db, "period_conflict")
    return period_view(row)


@router.post("/periods/{period_id}/reopen")
def reopen_period(period_id: str, payload: Reason, db: Db, principal: Annotated[Principal, Depends(require_permission("gl:period:reopen"))],
                  x_correlation_id: Corr = None):
    row = fetch(db, GLPeriod, period_id, principal.organization_id, "Period", lock=True)
    if row.status != "Closed":
        raise HTTPException(status_code=409, detail={"code": "period_not_closed"})
    row.status, row.reopened_by, row.reopen_reason = "Open", principal.subject, payload.reason
    audit(db, principal, "gl_period.reopened", "gl_period", row.id, {"code": row.code, "reason": payload.reason}, x_correlation_id)
    commit(db, "period_conflict")
    return period_view(row)


# ---- journals ---------------------------------------------------------------------------------------------------------------

def _new_number(entry_date: date) -> str:
    return f"JE-{entry_date:%Y%m%d}-{secrets.token_hex(4).upper()}"


@router.post("/journals", status_code=201)
def create_journal(payload: JournalCreate, db: Db, principal: Annotated[Principal, Depends(require_permission("gl:journal:write"))], x_correlation_id: Corr = None):
    org = principal.organization_id
    if payload.idempotency_key:
        existing = db.scalar(select(GLJournal).options(selectinload(GLJournal.lines))
                             .where(GLJournal.organization_id == org, GLJournal.idempotency_key == payload.idempotency_key))
        if existing:
            return journal_view(existing)
    _check_postable(_accounts(db, org, [l.account_id for l in payload.lines]))
    row = GLJournal(organization_id=org, journal_number=_new_number(payload.entry_date), idempotency_key=payload.idempotency_key,
                    entry_date=payload.entry_date, currency=payload.currency, description=payload.description, source_type=payload.source_type,
                    source_reference=payload.source_reference, status="Draft", total=sum((l.debit for l in payload.lines), ZERO),
                    created_by=principal.subject, lines=_build_lines(org, payload.lines))
    db.add(row)
    db.flush()
    audit(db, principal, "gl_journal.created", "gl_journal", row.id, {"journal_number": row.journal_number, "currency": row.currency, "total": str(row.total),
                                                                      "source_type": row.source_type}, x_correlation_id)
    commit(db, "journal_conflict")
    return journal_view(fetch(db, GLJournal, row.id, org, "Journal"))


@router.get("/journals")
def list_journals(db: Db, principal: Annotated[Principal, Depends(require_permission("gl:journal:read"))], status: str | None = None,
                  from_date: date | None = None, to_date: date | None = None, source_type: str | None = None,
                  source_id: str | None = None, limit: int = Query(default=50, ge=1, le=200), offset: int = Query(default=0, ge=0)):
    stmt = select(GLJournal).options(selectinload(GLJournal.lines)).where(GLJournal.organization_id == principal.organization_id)
    if status:
        stmt = stmt.where(GLJournal.status == status)
    if from_date:
        stmt = stmt.where(GLJournal.entry_date >= from_date)
    if to_date:
        stmt = stmt.where(GLJournal.entry_date <= to_date)
    if source_type:
        stmt = stmt.where(GLJournal.source_type == source_type)
    if source_id:
        stmt = stmt.where(GLJournal.source_id == source_id)
    rows = db.scalars(stmt.order_by(GLJournal.entry_date.desc(), GLJournal.created_at.desc()).offset(offset).limit(limit)).all()
    return [journal_view(j) for j in rows]


@router.get("/journals/{journal_id}")
def get_journal(journal_id: str, db: Db, principal: Annotated[Principal, Depends(require_permission("gl:journal:read"))]):
    return journal_view(fetch(db, GLJournal, journal_id, principal.organization_id, "Journal"))


def _check_manual(row: GLJournal):
    """A journal that a document posted must keep saying what the document says: it is posted as it is and, if wrong, reversed."""
    if row.source_event:
        raise HTTPException(status_code=409, detail={"code": "journal_from_document", "message": "This journal comes from a business document, so it cannot be changed or cancelled. Post it, then reverse it if it is wrong."})


@router.put("/journals/{journal_id}")
def update_journal(journal_id: str, payload: JournalIn, db: Db, principal: Annotated[Principal, Depends(require_permission("gl:journal:write"))],
                   x_correlation_id: Corr = None):
    org = principal.organization_id
    row = fetch(db, GLJournal, journal_id, org, "Journal", lock=True)
    if row.status != "Draft":
        raise HTTPException(status_code=409, detail={"code": "journal_not_draft", "message": "Only Draft journals can be edited; reverse a Posted journal instead"})
    _check_manual(row)
    if row.reversal_of_id:
        raise HTTPException(status_code=409, detail={"code": "reversal_not_editable"})
    if row.created_by != principal.subject:
        raise HTTPException(status_code=403, detail="Only the maker can edit a Draft journal")
    _check_postable(_accounts(db, org, [l.account_id for l in payload.lines]))
    row.entry_date, row.currency, row.description = payload.entry_date, payload.currency, payload.description
    row.source_type, row.source_reference = payload.source_type, payload.source_reference
    row.total = sum((l.debit for l in payload.lines), ZERO)
    row.lines.clear()
    db.flush()
    row.lines.extend(_build_lines(org, payload.lines))
    audit(db, principal, "gl_journal.updated", "gl_journal", row.id, {"journal_number": row.journal_number, "total": str(row.total)}, x_correlation_id)
    commit(db, "journal_conflict")
    return journal_view(fetch(db, GLJournal, row.id, org, "Journal"))


@router.post("/journals/{journal_id}/cancel")
def cancel_journal(journal_id: str, db: Db, principal: Annotated[Principal, Depends(require_permission("gl:journal:write"))], x_correlation_id: Corr = None):
    row = fetch(db, GLJournal, journal_id, principal.organization_id, "Journal", lock=True)
    if row.status != "Draft":
        raise HTTPException(status_code=409, detail={"code": "journal_not_draft"})
    _check_manual(row)
    row.status, row.cancelled_by = "Cancelled", principal.subject
    audit(db, principal, "gl_journal.cancelled", "gl_journal", row.id, {"journal_number": row.journal_number}, x_correlation_id)
    commit(db, "journal_conflict")
    return journal_view(row)


def _open_period_for(db: Session, org: str, entry_date: date) -> GLPeriod:
    # A shared lock until commit: the period cannot be closed between this check and the posting. Postings do not block each other.
    period = db.scalar(select(GLPeriod).where(GLPeriod.organization_id == org, GLPeriod.start_date <= entry_date, GLPeriod.end_date >= entry_date)
                       .with_for_update(read=True).execution_options(populate_existing=True))
    if not period:
        raise HTTPException(status_code=409, detail={"code": "no_period", "entry_date": str(entry_date), "message": f"No accounting period covers {entry_date}. Create the period first."})
    if period.status != "Open":
        raise HTTPException(status_code=409, detail={"code": "period_closed", "period": period.code, "entry_date": str(entry_date),
                                                     "message": f"The accounting period {period.code} is closed, so nothing can be posted on {entry_date}. Use a posting date in an open period, or reopen the period."})
    return period


@router.post("/journals/{journal_id}/post")
def post_journal(journal_id: str, db: Db, principal: Annotated[Principal, Depends(require_permission("gl:journal:post"))], x_correlation_id: Corr = None):
    org = principal.organization_id
    row = fetch(db, GLJournal, journal_id, org, "Journal", lock=True)
    if row.status != "Draft":
        raise HTTPException(status_code=409, detail={"code": "journal_not_draft"})
    if row.created_by == principal.subject:
        raise HTTPException(status_code=403, detail="The maker of a journal cannot post it")
    debits, credits = sum((l.debit for l in row.lines), ZERO), sum((l.credit for l in row.lines), ZERO)
    if len(row.lines) < 2 or money(debits) != money(credits):  # re-checked at posting time; the stored lines are authoritative
        raise HTTPException(status_code=409, detail={"code": "journal_not_balanced"})
    _check_postable(_accounts(db, org, [l.account_id for l in row.lines]))
    period = _open_period_for(db, org, row.entry_date)
    original = None
    if row.reversal_of_id:
        original = fetch(db, GLJournal, row.reversal_of_id, org, "Original journal", lock=True)
        if original.status != "Posted" or original.reversed_by_id:
            raise HTTPException(status_code=409, detail={"code": "original_not_reversible"})
    row.status, row.period_id, row.posted_by, row.posted_at = "Posted", period.id, principal.subject, now()
    if original is not None:
        original.reversed_by_id = row.id
    audit(db, principal, "gl_journal.posted", "gl_journal", row.id, {"journal_number": row.journal_number, "currency": row.currency,
                                                                     "total": str(money(row.total)), "period": period.code,
                                                                     "reversal_of": row.reversal_of_id}, x_correlation_id)
    commit(db, "journal_conflict")
    return journal_view(row)


@router.post("/journals/{journal_id}/reverse", status_code=201)
def reverse_journal(journal_id: str, payload: ReversalIn, db: Db, principal: Annotated[Principal, Depends(require_permission("gl:journal:reverse"))],
                    x_correlation_id: Corr = None):
    """Creates a Draft reversing journal (debits and credits swapped). A second person posts it; posting marks the original as reversed."""
    org = principal.organization_id
    original = fetch(db, GLJournal, journal_id, org, "Journal", lock=True)
    if original.status != "Posted":
        raise HTTPException(status_code=409, detail={"code": "journal_not_posted"})
    if original.reversal_of_id:
        raise HTTPException(status_code=409, detail={"code": "cannot_reverse_a_reversal"})
    if original.reversed_by_id or db.scalar(select(GLJournal).where(GLJournal.organization_id == org, GLJournal.reversal_of_id == original.id,
                                                                    GLJournal.status != "Cancelled")):
        raise HTTPException(status_code=409, detail={"code": "already_reversed"})
    entry_date = payload.entry_date or original.entry_date
    lines = [GLJournalLine(organization_id=org, line_no=l.line_no, account_id=l.account_id, debit=l.credit, credit=l.debit,
                           description=l.description, cost_center=l.cost_center, project_code=l.project_code) for l in original.lines]
    row = GLJournal(organization_id=org, journal_number=_new_number(entry_date), entry_date=entry_date, currency=original.currency,
                    description=payload.description or f"Reversal of {original.journal_number}", source_type="reversal",
                    source_reference=original.journal_number, status="Draft", total=original.total, created_by=principal.subject,
                    reversal_of_id=original.id, lines=lines)
    db.add(row)
    db.flush()
    audit(db, principal, "gl_journal.reversal_created", "gl_journal", row.id, {"journal_number": row.journal_number, "reversal_of": original.id}, x_correlation_id)
    commit(db, "journal_conflict")
    return journal_view(fetch(db, GLJournal, row.id, org, "Journal"))


# ---- reports ----------------------------------------------------------------------------------------------------------------

def _balances(db: Session, org: str, currency: str | None, from_date: date | None, to_date: date | None):
    """Posted debit/credit totals per (currency, account)."""
    conditions = [GLJournal.organization_id == org, GLJournal.status == "Posted"]
    if currency:
        conditions.append(GLJournal.currency == currency)
    if from_date:
        conditions.append(GLJournal.entry_date >= from_date)
    if to_date:
        conditions.append(GLJournal.entry_date <= to_date)
    stmt = (select(GLJournal.currency, GLJournalLine.account_id, func.sum(GLJournalLine.debit), func.sum(GLJournalLine.credit))
            .join(GLJournal, and_(GLJournal.id == GLJournalLine.journal_id, GLJournalLine.organization_id == GLJournal.organization_id))
            .where(*conditions).group_by(GLJournal.currency, GLJournalLine.account_id))
    out: dict[str, dict[str, tuple[Decimal, Decimal]]] = defaultdict(dict)
    for cur, account_id, debit, credit in db.execute(stmt).all():
        out[cur][account_id] = (money(debit), money(credit))
    return out


def _natural(account_type: str, debit: Decimal, credit: Decimal) -> Decimal:
    return debit - credit if account_type in DEBIT_NORMAL else credit - debit


@router.get("/trial-balance")
def trial_balance(db: Db, principal: Annotated[Principal, Depends(require_permission("gl:report:read"))], as_of: date | None = None,
                  from_date: date | None = None, currency: str | None = Query(default=None, pattern="^[A-Z]{3}$")):
    org = principal.organization_id
    data = _balances(db, org, currency, from_date, as_of)
    accounts = {a.id: a for a in db.scalars(select(GLAccount).where(GLAccount.organization_id == org)).all()}
    result = []
    for cur in sorted(data):
        rows, total_dr, total_cr = [], ZERO, ZERO
        for account_id, (debit, credit) in sorted(data[cur].items(), key=lambda kv: accounts[kv[0]].code):
            a, net = accounts[account_id], debit - credit
            rows.append({"account_id": a.id, "code": a.code, "name": a.name, "account_type": a.account_type, "debit_total": str(debit),
                         "credit_total": str(credit), "balance_debit": str(net if net > 0 else ZERO), "balance_credit": str(-net if net < 0 else ZERO)})
            total_dr, total_cr = total_dr + debit, total_cr + credit
        result.append({"currency": cur, "accounts": rows, "total_debit": str(total_dr), "total_credit": str(total_cr), "balanced": total_dr == total_cr})
    return {"as_of": as_of, "from_date": from_date, "currencies": result}


@router.get("/accounts/{account_id}/ledger")
def account_ledger(account_id: str, db: Db, principal: Annotated[Principal, Depends(require_permission("gl:report:read"))],
                   currency: str = Query(pattern="^[A-Z]{3}$"), from_date: date | None = None, to_date: date | None = None,
                   limit: int = Query(default=500, ge=1, le=2000)):
    org = principal.organization_id
    account = fetch(db, GLAccount, account_id, org, "Account")
    opening = ZERO
    if from_date:
        before = db.execute(select(func.sum(GLJournalLine.debit), func.sum(GLJournalLine.credit)).join(GLJournal, GLJournal.id == GLJournalLine.journal_id)
                            .where(GLJournalLine.organization_id == org, GLJournalLine.account_id == account.id, GLJournal.status == "Posted",
                                   GLJournal.currency == currency, GLJournal.entry_date < from_date)).one()
        opening = _natural(account.account_type, money(before[0]), money(before[1]))
    stmt = (select(GLJournal, GLJournalLine).join(GLJournalLine, GLJournal.id == GLJournalLine.journal_id)
            .where(GLJournalLine.organization_id == org, GLJournalLine.account_id == account.id, GLJournal.status == "Posted", GLJournal.currency == currency))
    if from_date:
        stmt = stmt.where(GLJournal.entry_date >= from_date)
    if to_date:
        stmt = stmt.where(GLJournal.entry_date <= to_date)
    running, entries = opening, []
    for journal, line in db.execute(stmt.order_by(GLJournal.entry_date, GLJournal.posted_at, GLJournalLine.line_no).limit(limit)).all():
        running += _natural(account.account_type, money(line.debit), money(line.credit))
        entries.append({"journal_id": journal.id, "journal_number": journal.journal_number, "entry_date": journal.entry_date, "description": line.description or journal.description,
                        "debit": str(money(line.debit)), "credit": str(money(line.credit)), "balance": str(running),
                        "source_type": journal.source_type, "source_reference": journal.source_reference, "source_event": journal.source_event, "source_id": journal.source_id})
    return {"account": account_view(account), "currency": currency, "opening_balance": str(opening), "entries": entries, "closing_balance": str(running),
            "truncated": len(entries) == limit}


@router.get("/financial-statements")
def financial_statements(db: Db, principal: Annotated[Principal, Depends(require_permission("gl:report:read"))], to_date: date,
                         currency: str = Query(pattern="^[A-Z]{3}$"), from_date: date | None = None):
    """Income statement for [from_date, to_date] and balance sheet as of to_date. Unclosed income and expense up to to_date is shown as
    accumulated earnings inside equity (no year-end closing entries are generated)."""
    org = principal.organization_id
    accounts = {a.id: a for a in db.scalars(select(GLAccount).where(GLAccount.organization_id == org)).all()}

    def section(data, types):
        rows, total = [], ZERO
        for account_id, (debit, credit) in sorted(data.items(), key=lambda kv: accounts[kv[0]].code):
            a = accounts[account_id]
            if a.account_type in types:
                amount = _natural(a.account_type, debit, credit)
                rows.append({"account_id": a.id, "code": a.code, "name": a.name, "account_type": a.account_type, "amount": str(amount)})
                total += amount
        return rows, total

    period = _balances(db, org, currency, from_date, to_date).get(currency, {})
    income, total_income = section(period, {"income"})
    expense, total_expense = section(period, {"expense"})
    cumulative = _balances(db, org, currency, None, to_date).get(currency, {})
    assets, total_assets = section(cumulative, {"asset"})
    liabilities, total_liabilities = section(cumulative, {"liability"})
    equity, total_equity = section(cumulative, {"equity"})
    _, cum_income = section(cumulative, {"income"})
    _, cum_expense = section(cumulative, {"expense"})
    earnings = cum_income - cum_expense
    return {"currency": currency, "from_date": from_date, "to_date": to_date,
            "income_statement": {"income": income, "expenses": expense, "total_income": str(total_income), "total_expenses": str(total_expense),
                                 "net_income": str(total_income - total_expense)},
            "balance_sheet": {"assets": assets, "liabilities": liabilities, "equity": equity, "accumulated_earnings": str(earnings),
                              "total_assets": str(total_assets), "total_liabilities": str(total_liabilities),
                              "total_equity": str(total_equity + earnings),
                              "balanced": total_assets == total_liabilities + total_equity + earnings}}
