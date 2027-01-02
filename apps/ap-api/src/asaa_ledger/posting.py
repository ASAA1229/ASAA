"""Subledger posting: a business document (supplier invoice, payment, customer invoice, receipt, note, refund, expense claim, payroll run)
writes its own balanced journal.

Rules kept here:
- the organization chooses every account (GLPostingProfile, proposed by one person and approved by another). Nothing is guessed: an account
  that is needed but not chosen stops the step with a message that names it;
- an area without an approved choice posts nothing and behaves as it did before;
- the journal is written in the transaction of the business step. If it cannot be written, the step does not happen either;
- one document posts one event once (unique index uq_gl_journal_source);
- the entry date needs an Open period, exactly as for manual journals;
- the ledger rule "the maker of a journal cannot post it" also holds here. When the step was taken by someone other than the person who
  made the document, the journal is Posted at once. When one person did both, it waits as a Draft for a second person;
- a journal from a document is never edited. Voiding the document writes the opposite journal.
"""
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from asaa_ap.models import ARCreditNote, ARDebitNote, ARInvoice, ARReceipt, ARRefund
from asaa_ap.org_time import org_today_or_none
from asaa_ap.security import Principal
from asaa_ledger.api import ZERO, _accounts, _check_postable, _new_number, _open_period_for, audit, money, now
from asaa_ledger.models import GLJournal, GLJournalLine, GLPostingProfile
from asaa_payables.models import PaymentBatch, SupplierInvoice
from asaa_people.models import PayrollEntry, PayrollEntryLine, PayrollPeriod, PayrollRun
from asaa_workforce_finance.models import ExpenseClaim

BALANCE = ("asset", "liability")


@dataclass(frozen=True)
class Key:
    label: str
    account_types: tuple[str, ...]
    required: bool = True
    detail: str | None = None  # what a more specific account can be chosen for


# The accounts each area needs. An optional one is only needed by documents that carry that kind of amount.
AREAS: dict[str, tuple[str, dict[str, Key]]] = {
    "ap": ("Payables", {
        "payable": Key("Supplier payables", ("liability",)),
        "purchases": Key("Purchases (before tax)", ("expense", "asset")),
        "bank": Key("Bank or cash paid from", BALANCE),
        "input_tax": Key("Tax on purchases", ("asset", "liability", "expense"), required=False)}),
    "ar": ("Receivables", {
        "receivable": Key("Customer receivables", ("asset",)),
        "revenue": Key("Sales (before tax)", ("income",)),
        "bank": Key("Bank or cash received into", BALANCE),
        "output_tax": Key("Tax on sales", ("liability",), required=False),
        "credit_notes": Key("Credit notes given", ("income", "expense"), required=False),
        "debit_notes": Key("Debit notes charged", ("income",), required=False)}),
    "expense": ("Expense claims", {
        "expenses": Key("Employee expenses", ("expense", "asset"), detail="expense category"),
        "employee_payable": Key("Owed to employees for expenses", ("liability",)),
        "bank": Key("Bank or cash paid from", BALANCE)}),
    "payroll": ("Payroll", {
        "salary_expense": Key("Salaries (gross)", ("expense",)),
        "net_pay_payable": Key("Net pay owed to employees", ("liability",)),
        "deductions_payable": Key("Deductions and tax withheld", ("liability",), required=False, detail="payroll line code"),
        "contribution_expense": Key("Employer contributions (cost)", ("expense",), required=False, detail="payroll line code"),
        "contribution_payable": Key("Employer contributions owed", ("liability",), required=False, detail="payroll line code")}),
}


def normal_detail(value: str | None) -> str:
    return " ".join((value or "").upper().split())


@dataclass
class Entry:
    """What one document event says, before accounts are chosen."""
    maker: str
    document_date: date
    currency: str
    reference: str
    description: str
    amounts: list[tuple[str, str, str, Decimal]] = field(default_factory=list)  # (debit | credit, key, detail, amount)

    def debit(self, key, amount, detail=""):
        self.amounts.append(("debit", key, normal_detail(detail), Decimal(amount)))

    def credit(self, key, amount, detail=""):
        self.amounts.append(("credit", key, normal_detail(detail), Decimal(amount)))


def _day(db: Session, org: str, instant: datetime) -> date:
    """The organization's calendar date of a recorded moment (UTC until a time zone is set)."""
    if instant.tzinfo is None:  # SQLite drops the zone; every timestamp is stored in UTC
        instant = instant.replace(tzinfo=timezone.utc)
    return org_today_or_none(db, org, instant) or instant.astimezone(timezone.utc).date()


def _ap_invoice(db, row: SupplierInvoice) -> Entry:
    e = Entry(row.captured_by, row.invoice_date, row.currency, row.invoice_number, f"Supplier invoice {row.invoice_number}")
    e.debit("purchases", row.total - row.tax_total)
    e.debit("input_tax", row.tax_total)
    e.credit("payable", row.total)
    return e


def _ap_payment(db, row: PaymentBatch) -> Entry:
    e = Entry(row.created_by, _day(db, row.organization_id, row.paid_at), row.currency, row.payment_reference, f"Supplier payment {row.payment_reference}")
    e.debit("payable", row.total)
    e.credit("bank", row.total)
    return e


def _ar_invoice(db, row: ARInvoice) -> Entry:
    number = row.invoice_number or row.id
    e = Entry(row.created_by, row.issue_date, row.currency, number, f"Customer invoice {number}")
    e.debit("receivable", row.total)
    e.credit("revenue", row.subtotal)
    e.credit("output_tax", row.tax_total)
    return e


def _ar_receipt(db, row: ARReceipt) -> Entry:
    """The whole receipt reduces what the customer owes, allocated to an invoice or not, as on the customer statement."""
    reference = row.reference or row.id
    e = Entry(row.created_by, row.received_date, row.currency, reference, f"Customer receipt {reference}")
    e.debit("bank", row.amount)
    e.credit("receivable", row.amount)
    return e


def _note_reference(db, row) -> str:
    return db.scalar(select(ARInvoice.invoice_number).where(ARInvoice.id == row.invoice_id)) or row.invoice_id


def _ar_credit_note(db, row: ARCreditNote) -> Entry:
    number = _note_reference(db, row)
    e = Entry(row.created_by, _day(db, row.organization_id, row.reviewed_at), row.currency, number, f"Credit note on customer invoice {number}")
    e.debit("credit_notes", row.amount)
    e.credit("receivable", row.amount)
    return e


def _ar_debit_note(db, row: ARDebitNote) -> Entry:
    number = _note_reference(db, row)
    e = Entry(row.created_by, _day(db, row.organization_id, row.reviewed_at), row.currency, number, f"Debit note on customer invoice {number}")
    e.debit("receivable", row.amount)
    e.credit("debit_notes", row.amount)
    return e


def _ar_refund(db, row: ARRefund) -> Entry:
    e = Entry(row.created_by, _day(db, row.organization_id, row.refunded_at), row.currency, row.payment_reference, f"Customer refund {row.payment_reference}")
    e.debit("receivable", row.amount)
    e.credit("bank", row.amount)
    return e


def _expense_claim(db, row: ExpenseClaim) -> Entry:
    e = Entry(row.employee_subject, _day(db, row.organization_id, row.reviewed_at), row.currency, row.id, f"Expense claim, {row.category_code}")
    e.debit("expenses", row.amount, row.category_code)
    e.credit("employee_payable", row.amount)
    return e


def _expense_reimbursement(db, row: ExpenseClaim) -> Entry:
    e = Entry(row.employee_subject, _day(db, row.organization_id, row.reimbursed_at), row.currency, row.reimbursement_reference or row.id, "Expense reimbursement")
    e.debit("employee_payable", row.amount)
    e.credit("bank", row.amount)
    return e


def _payroll_run(db, row: PayrollRun) -> Entry:
    """One journal for the whole run: totals only, no person is named in the ledger."""
    org = row.organization_id
    period_end = db.scalar(select(PayrollPeriod.end_date).where(PayrollPeriod.id == row.period_id, PayrollPeriod.organization_id == org))
    e = Entry(row.created_by, period_end, row.currency, row.run_code, f"Payroll run {row.run_code}")
    lines: dict[str, list[PayrollEntryLine]] = {}
    for line in db.scalars(select(PayrollEntryLine).where(PayrollEntryLine.organization_id == org, PayrollEntryLine.run_id == row.id)):
        lines.setdefault(line.entry_id, []).append(line)
    for item in db.scalars(select(PayrollEntry).where(PayrollEntry.organization_id == org, PayrollEntry.run_id == row.id)):
        own = lines.get(item.id, [])
        if any(line.rate is not None and line.basis_amount != item.gross_amount for line in own):
            raise HTTPException(status_code=409, detail={"code": "payroll_lines_out_of_date", "message": "A gross amount was changed after the payroll rules were applied, so the calculated lines no longer match it. Request changes, calculate the run again and resubmit it."})
        e.debit("salary_expense", item.gross_amount)
        e.credit("net_pay_payable", item.net_amount)
        withheld = [line for line in own if line.borne_by == "employee"]
        if sum((line.amount for line in withheld), ZERO) == item.deduction_total:
            for line in withheld:
                e.credit("deductions_payable", line.amount, line.code)
        else:  # the total was entered by hand, so the calculated lines do not explain it
            e.credit("deductions_payable", item.deduction_total)
        for line in own:
            if line.borne_by == "employer":
                e.debit("contribution_expense", line.amount, line.code)
                e.credit("contribution_payable", line.amount, line.code)
    return e


@dataclass(frozen=True)
class Event:
    area: str
    label: str
    model: type
    statuses: tuple[str, ...]  # the document has reached this event
    dated_by: str  # column used to order and narrow the search for documents that are not posted yet
    build: Callable[[Session, object], Entry]


EVENTS: dict[str, Event] = {
    "ap_invoice.approved": Event("ap", "Supplier invoice", SupplierInvoice, ("Approved", "In Payment Batch", "Paid"), "invoice_date", _ap_invoice),
    "ap_payment.recorded": Event("ap", "Supplier payment", PaymentBatch, ("Paid",), "paid_at", _ap_payment),
    "ar_invoice.issued": Event("ar", "Customer invoice", ARInvoice, ("Issued", "Partially Paid", "Paid", "Credited"), "issue_date", _ar_invoice),
    "ar_receipt.recorded": Event("ar", "Customer receipt", ARReceipt, ("Recorded",), "received_date", _ar_receipt),
    "ar_credit_note.approved": Event("ar", "Credit note", ARCreditNote, ("Approved",), "reviewed_at", _ar_credit_note),
    "ar_debit_note.approved": Event("ar", "Debit note", ARDebitNote, ("Approved",), "reviewed_at", _ar_debit_note),
    "ar_refund.paid": Event("ar", "Customer refund", ARRefund, ("Refunded",), "refunded_at", _ar_refund),
    "expense_claim.approved": Event("expense", "Expense claim", ExpenseClaim, ("Approved", "Reimbursement Recorded"), "reviewed_at", _expense_claim),
    "expense_claim.reimbursed": Event("expense", "Expense reimbursement", ExpenseClaim, ("Reimbursement Recorded",), "reimbursed_at", _expense_reimbursement),
    "payroll_run.approved": Event("payroll", "Payroll run", PayrollRun, ("Approved", "Closed"), "approved_at", _payroll_run),
}
VOIDED = "ar_invoice.voided"


def active_profile(db: Session, org: str, area: str) -> GLPostingProfile | None:
    return db.scalar(select(GLPostingProfile).options(selectinload(GLPostingProfile.accounts))
                     .where(GLPostingProfile.organization_id == org, GLPostingProfile.area == area, GLPostingProfile.status == "Approved"))


def _lines(profile: GLPostingProfile, entry: Entry) -> list[GLJournalLine]:
    """One line per side and account. Amounts are already whole cents; they are added, never split or rounded."""
    chosen = {(a.key, a.detail): a.account_id for a in profile.accounts}
    totals: dict[tuple[str, str], Decimal] = {}
    for side, key, detail, amount in entry.amounts:
        if amount == 0:
            continue
        account_id = chosen.get((key, detail)) or chosen.get((key, ""))
        if not account_id:
            label = AREAS[profile.area][1][key].label
            what = f'"{label}"' + (f" ({detail})" if detail else "")
            raise HTTPException(status_code=409, detail={"code": "posting_account_missing", "area": profile.area, "key": key,
                                                         "message": f"No ledger account is chosen for {what} under {AREAS[profile.area][0]}. Add it in Posting accounts on the Accounting & reconciliation page, have it approved, and try again."})
        totals[side, account_id] = totals.get((side, account_id), ZERO) + amount
    ordered = sorted(totals.items(), key=lambda item: item[0][0] != "debit")
    return [GLJournalLine(organization_id=profile.organization_id, line_no=i, account_id=account_id,
                          debit=amount if side == "debit" else ZERO, credit=amount if side == "credit" else ZERO)
            for i, ((side, account_id), amount) in enumerate(ordered, start=1)]


def _save(db: Session, principal: Principal, journal: GLJournal, maker: str, correlation_id: str | None) -> GLJournal:
    """Balance, accounts and period are checked as for a manual journal; then it is Posted, or left as a Draft when one person did everything."""
    debits, credits = sum((l.debit for l in journal.lines), ZERO), sum((l.credit for l in journal.lines), ZERO)
    if len(journal.lines) < 2 or debits != credits or debits != money(debits):
        raise HTTPException(status_code=409, detail={"code": "journal_not_balanced", "message": f"{journal.description} does not balance (debits {debits}, credits {credits}), so it cannot be posted."})
    _check_postable(_accounts(db, journal.organization_id, [l.account_id for l in journal.lines]))
    period = _open_period_for(db, journal.organization_id, journal.entry_date)
    journal.total, journal.created_by, journal.status = debits, maker, "Draft"
    if maker != principal.subject:
        journal.status, journal.period_id, journal.posted_by, journal.posted_at = "Posted", period.id, principal.subject, now()
    db.add(journal)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail={"code": "already_posted", "message": "This document is already in the ledger."}) from None
    audit(db, principal, "gl_journal.posted" if journal.status == "Posted" else "gl_journal.created", "gl_journal", journal.id,
          {"journal_number": journal.journal_number, "currency": journal.currency, "total": str(debits), "period": period.code,
           "source_type": journal.source_type, "source_event": journal.source_event, "source_id": journal.source_id,
           "reversal_of": journal.reversal_of_id}, correlation_id)
    return journal


def post_document(db: Session, principal: Principal, event: str, row, correlation_id: str | None, posting_date: date | None = None) -> GLJournal | None:
    """Write the journal of one document event in the caller's transaction. Returns None when the area posts nothing (no approved
    accounts, not started yet, or a zero document). Raises 409 before anything is committed when it cannot be posted."""
    spec, org = EVENTS[event], principal.organization_id
    profile = active_profile(db, org, spec.area)
    if profile is None or _day(db, org, now()) < profile.start_date:
        return None
    entry = spec.build(db, row)
    lines = _lines(profile, entry)
    if not lines:
        return None
    if posting_date and posting_date < entry.document_date:
        raise HTTPException(status_code=422, detail={"code": "posting_date_before_document", "message": f"The posting date cannot be before the document date {entry.document_date}."})
    entry_date = posting_date or entry.document_date
    if entry_date < profile.start_date:
        raise HTTPException(status_code=409, detail={"code": "before_posting_start", "entry_date": str(entry_date),
                                                     "message": f"{entry.description} is dated {entry_date}, before ledger posting started on {profile.start_date}. Use a posting date on or after that day."})
    return _save(db, principal, GLJournal(
        organization_id=org, journal_number=_new_number(entry_date), entry_date=entry_date, currency=entry.currency, description=entry.description[:500],
        source_type=spec.area, source_reference=entry.reference[:128], source_event=event, source_id=row.id, posting_profile_id=profile.id, lines=lines), entry.maker, correlation_id)


def post_invoice_void(db: Session, principal: Principal, invoice: ARInvoice, correlation_id: str | None) -> GLJournal | None:
    """Undo a voided customer invoice in the ledger. This follows the original journal, not the current accounts, so it also works after
    the accounts changed or posting was stopped."""
    org = principal.organization_id
    original = db.scalar(select(GLJournal).options(selectinload(GLJournal.lines)).where(
        GLJournal.organization_id == org, GLJournal.source_event == "ar_invoice.issued", GLJournal.source_id == invoice.id).with_for_update())
    if original is None or original.status == "Cancelled":
        return None
    if original.status == "Draft":  # never reached the ledger: nothing to reverse
        original.status, original.cancelled_by = "Cancelled", principal.subject
        audit(db, principal, "gl_journal.cancelled", "gl_journal", original.id, {"journal_number": original.journal_number, "source_event": VOIDED, "source_id": invoice.id}, correlation_id)
        return None
    if original.reversed_by_id or db.scalar(select(GLJournal.id).where(GLJournal.organization_id == org, GLJournal.reversal_of_id == original.id, GLJournal.status != "Cancelled")):
        return None  # a correction by hand already undoes it
    entry_date = max(original.entry_date, _day(db, org, now()))
    lines = [GLJournalLine(organization_id=org, line_no=l.line_no, account_id=l.account_id, debit=l.credit, credit=l.debit) for l in original.lines]
    journal = _save(db, principal, GLJournal(
        organization_id=org, journal_number=_new_number(entry_date), entry_date=entry_date, currency=original.currency, description=f"Void of {original.description[0].lower()}{original.description[1:]}"[:500],
        source_type="reversal", source_reference=original.journal_number, source_event=VOIDED, source_id=invoice.id, posting_profile_id=original.posting_profile_id,
        reversal_of_id=original.id, lines=lines), invoice.created_by, correlation_id)
    if journal.status == "Posted":
        original.reversed_by_id = journal.id
    return journal


def unposted(db: Session, org: str, limit: int) -> list[dict]:
    """Documents dated on or after the posting start that have no journal, for example because they were approved before the accounts were."""
    found = []
    for event, spec in EVENTS.items():
        profile = active_profile(db, org, spec.area)
        if profile is None:
            continue
        column = getattr(spec.model, spec.dated_by)
        # A day of slack for time zones; the exact date is checked below. Payroll is dated by its period, not by its approval.
        since = profile.start_date - timedelta(days=1)
        stmt = select(spec.model).where(
            spec.model.organization_id == org, spec.model.status.in_(spec.statuses),
            ~select(GLJournal.id).where(GLJournal.organization_id == org, GLJournal.source_event == event, GLJournal.source_id == spec.model.id).exists())
        if spec.area == "payroll":
            stmt = stmt.where(PayrollRun.period_id.in_(select(PayrollPeriod.id).where(PayrollPeriod.organization_id == org, PayrollPeriod.end_date >= profile.start_date)))
        else:
            stmt = stmt.where(column >= (since if spec.dated_by.endswith("_date") else datetime.combine(since, datetime.min.time(), timezone.utc)))
        for row in db.scalars(stmt.order_by(column).limit(limit)):
            item = {"source_event": event, "source_id": row.id, "document": spec.label, "area": spec.area, "currency": row.currency, "problem": None}
            try:
                entry = spec.build(db, row)
            except HTTPException as exc:
                found.append({**item, "reference": None, "document_date": None, "total": None, "problem": exc.detail["message"]})
                continue
            total = sum((amount for side, _, _, amount in entry.amounts if side == "debit"), ZERO)
            if entry.document_date >= profile.start_date and total:
                found.append({**item, "reference": entry.reference, "document_date": entry.document_date, "total": str(money(total))})
    return found[:limit]
