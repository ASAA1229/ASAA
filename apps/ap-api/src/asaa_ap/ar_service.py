from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from sqlalchemy.orm.exc import StaleDataError

from asaa_ap.models import AuditEvent, ARCreditNote, ARCustomer, ARDebitNote, ARRefund, ARInvoice, ARInvoiceLine, ARReceipt, ARReceiptAllocation
from asaa_ap.schemas_ar import ARCustomerCreate, ARCustomerStatusChange, ARCustomerUpdate, ARInvoiceCreate, ARReceiptCreate
from asaa_ap.security import Principal
from asaa_governance.scope import AccessScope
from asaa_integration.emitter import emit_for_audit
from asaa_ledger.posting import post_document


CENT = Decimal("0.01")


def money(value: Decimal) -> Decimal:
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


def audit(db: Session, principal: Principal, action: str, entity_type: str, entity_id: str, details: dict, correlation_id: str | None):
    db.add(AuditEvent(
        organization_id=principal.organization_id, actor_id=principal.subject,
        action=action, entity_type=entity_type, entity_id=entity_id,
        details=details, correlation_id=correlation_id,
    ))
    emit_for_audit(db, principal.organization_id, principal.subject, action, entity_id, details, correlation_id)


def create_customer(db: Session, payload: ARCustomerCreate, principal: Principal, correlation_id: str | None, scope: AccessScope | None = None):
    if scope is not None:
        scope.require_unrestricted()  # a new customer cannot be placed inside a restricted scope
    stmt = select(ARCustomer).where(ARCustomer.organization_id == principal.organization_id)
    rows = db.scalars(stmt).all()
    normalized = " ".join(payload.legal_name.casefold().split())
    for row in rows:
        if " ".join(row.legal_name.casefold().split()) == normalized or (
            payload.email and row.email and payload.email.casefold() == row.email.casefold()
        ):
            raise HTTPException(status_code=409, detail={"code": "possible_duplicate_customer", "customer_id": row.id})
    row = ARCustomer(
        organization_id=principal.organization_id, customer_code=payload.customer_code,
        legal_name=payload.legal_name, trading_name=payload.trading_name, email=payload.email,
        phone=payload.phone, billing_address=payload.billing_address,
        status="Active", created_by=principal.subject,
    )
    db.add(row)
    try:
        db.flush()
        audit(db, principal, "customer.created", "customer", row.id, {"status": row.status}, correlation_id)
        db.commit()
        db.refresh(row)
        return row
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail={"code": "customer_code_conflict"}) from None


def update_customer(db: Session, customer_id: str, payload: ARCustomerUpdate, principal: Principal, correlation_id: str | None, scope: AccessScope | None = None):
    row = get_customer(db, customer_id, principal.organization_id, scope)
    changes = payload.model_dump(exclude_unset=True)
    if "legal_name" in changes and not changes["legal_name"]:
        raise HTTPException(status_code=422, detail="legal_name cannot be cleared")
    if not changes:
        return row
    legal = changes.get("legal_name", row.legal_name)
    email = changes.get("email", row.email)
    normalized = " ".join(legal.casefold().split())
    others = db.scalars(select(ARCustomer).where(ARCustomer.organization_id == principal.organization_id, ARCustomer.id != row.id)).all()
    for other in others:
        if " ".join(other.legal_name.casefold().split()) == normalized or (email and other.email and email.casefold() == other.email.casefold()):
            raise HTTPException(status_code=409, detail={"code": "possible_duplicate_customer", "customer_id": other.id})
    for key, value in changes.items():
        setattr(row, key, value)
    try:
        db.flush()
        audit(db, principal, "customer.updated", "customer", row.id, {"fields": sorted(changes)}, correlation_id)
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail={"code": "customer_code_conflict"}) from None
    db.refresh(row)
    return row


def change_customer_status(db: Session, customer_id: str, payload: ARCustomerStatusChange, principal: Principal, correlation_id: str | None,
                           scope: AccessScope | None = None):
    """Active customers can be invoiced; On Hold and Inactive customers cannot receive new invoices (see create_invoice)."""
    row = get_customer(db, customer_id, principal.organization_id, scope)
    if row.status == payload.status:
        raise HTTPException(status_code=409, detail={"code": "status_unchanged", "status": row.status})
    previous = row.status
    row.status = payload.status
    audit(db, principal, "customer.status_changed", "customer", row.id, {"from": previous, "to": payload.status, "reason": payload.reason}, correlation_id)
    db.commit()
    db.refresh(row)
    return row


def customer_clause(scope: AccessScope):
    return scope.clause(customer=ARCustomer.id, record=ARCustomer.id)


def invoice_clause(scope: AccessScope):
    return scope.clause(customer=ARInvoice.customer_id, record=ARInvoice.id)


def receipt_clause(scope: AccessScope):
    return scope.clause(customer=ARReceipt.customer_id, record=ARReceipt.id)


def get_customer(db: Session, customer_id: str, organization_id: str, scope: AccessScope | None = None):
    """With a data scope, a customer outside it is reported as not found."""
    stmt = select(ARCustomer).where(ARCustomer.id == customer_id, ARCustomer.organization_id == organization_id)
    if scope is not None:
        stmt = stmt.where(customer_clause(scope))
    row = db.scalar(stmt)
    if not row:
        raise HTTPException(status_code=404, detail="Customer not found")
    return row


def amount_paid(db: Session, invoice_id: str) -> Decimal:
    value = db.scalar(select(func.coalesce(func.sum(ARReceiptAllocation.amount), 0)).join(
        ARReceipt, ARReceipt.id == ARReceiptAllocation.receipt_id
    ).where(
        ARReceiptAllocation.invoice_id == invoice_id, ARReceipt.status == "Recorded"
    ))
    return money(Decimal(value or 0))


def amount_credited(db: Session, invoice_id: str) -> Decimal:
    """Total of approved credit notes applied to the invoice."""
    value = db.scalar(select(func.coalesce(func.sum(ARCreditNote.amount), 0)).where(
        ARCreditNote.invoice_id == invoice_id, ARCreditNote.status == "Approved"))
    return money(Decimal(value or 0))


def amount_debited(db: Session, invoice_id: str) -> Decimal:
    """Total of approved debit notes applied to the invoice."""
    value = db.scalar(select(func.coalesce(func.sum(ARDebitNote.amount), 0)).where(
        ARDebitNote.invoice_id == invoice_id, ARDebitNote.status == "Approved"))
    return money(Decimal(value or 0))


def net_credit(db: Session, invoice_id: str) -> Decimal:
    """Approved credits less approved debits: subtracted (with receipts) from the invoice total to get the outstanding balance. Negative when debits exceed credits."""
    return money(amount_credited(db, invoice_id) - amount_debited(db, invoice_id))


def receipt_unapplied(db: Session, receipt: ARReceipt) -> Decimal:
    """Receipt amount not allocated to invoices and not reserved by a live refund (Pending Approval, Approved or Refunded)."""
    applied = db.scalar(select(func.coalesce(func.sum(ARReceiptAllocation.amount), 0)).where(ARReceiptAllocation.receipt_id == receipt.id))
    refunds = db.scalar(select(func.coalesce(func.sum(ARRefund.amount), 0)).where(
        ARRefund.receipt_id == receipt.id, ARRefund.status.in_(["Pending Approval", "Approved", "Refunded"])))
    return money(receipt.amount - Decimal(applied or 0) - Decimal(refunds or 0))


def settled_status(total: Decimal, paid: Decimal, credited: Decimal) -> str:
    """Invoice status after settlement: Paid (cash settled, possibly with credits), Credited (credits alone settled it) or Partially Paid."""
    balance = money(total - paid - credited)
    if balance == 0:
        return "Paid" if paid > 0 else "Credited"
    return "Partially Paid"


def invoice_view(db: Session, invoice: ARInvoice) -> dict:
    paid = amount_paid(db, invoice.id)
    credited = amount_credited(db, invoice.id)
    debited = amount_debited(db, invoice.id)
    lines = db.scalars(select(ARInvoiceLine).where(ARInvoiceLine.invoice_id == invoice.id)).all()
    return {
        "id": invoice.id, "organization_id": invoice.organization_id, "customer_id": invoice.customer_id,
        "invoice_number": invoice.invoice_number, "currency": invoice.currency,
        "issue_date": invoice.issue_date, "due_date": invoice.due_date, "status": invoice.status,
        "subtotal": invoice.subtotal, "tax_total": invoice.tax_total, "total": invoice.total,
        "amount_paid": paid, "amount_credited": credited, "amount_debited": debited, "outstanding": money(invoice.total - paid - credited + debited), "notes": invoice.notes,
        "version": invoice.version, "created_at": invoice.created_at, "created_by": invoice.created_by,
        "lines": lines,
    }


def create_invoice(db: Session, payload: ARInvoiceCreate, principal: Principal, correlation_id: str | None, scope: AccessScope | None = None):
    customer = get_customer(db, payload.customer_id, principal.organization_id, scope)
    if customer.status != "Active":
        raise HTTPException(status_code=409, detail="Customer account is not active")
    subtotal = Decimal("0")
    tax_total = Decimal("0")
    line_rows = []
    for item in payload.lines:
        net = money(item.quantity * item.unit_price)
        tax = money(item.tax_amount)
        subtotal += net
        tax_total += tax
        line_rows.append((item, net + tax))
    subtotal, tax_total = money(subtotal), money(tax_total)
    total = money(subtotal + tax_total)
    row = ARInvoice(
        organization_id=principal.organization_id, customer_id=customer.id,
        invoice_number=payload.invoice_number, currency=payload.currency,
        issue_date=payload.issue_date, due_date=payload.due_date, status="Draft",
        subtotal=subtotal, tax_total=tax_total, total=total, notes=payload.notes,
        created_by=principal.subject,
    )
    db.add(row)
    try:
        db.flush()
        for item, line_total in line_rows:
            db.add(ARInvoiceLine(
                invoice_id=row.id, description=item.description, quantity=item.quantity,
                unit_price=item.unit_price, tax_amount=money(item.tax_amount), line_total=line_total,
            ))
        audit(db, principal, "invoice.created", "ar_invoice", row.id, {
            "customer_id": customer.id, "currency": row.currency, "total": str(total), "status": "Draft"
        }, correlation_id)
        db.commit()
        db.refresh(row)
        return invoice_view(db, row)
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail={"code": "invoice_number_conflict"}) from None


def list_invoices(db: Session, principal: Principal, status: str | None, customer_id: str | None, limit: int, offset: int, scope: AccessScope | None = None):
    stmt = select(ARInvoice).where(ARInvoice.organization_id == principal.organization_id)
    if scope is not None:
        stmt = stmt.where(invoice_clause(scope))
    if status:
        stmt = stmt.where(ARInvoice.status == status)
    if customer_id:
        stmt = stmt.where(ARInvoice.customer_id == customer_id)
    rows = db.scalars(stmt.order_by(ARInvoice.created_at.desc()).offset(offset).limit(limit)).all()
    return [invoice_view(db, row) for row in rows]


def get_invoice(db: Session, invoice_id: str, principal: Principal, scope: AccessScope | None = None):
    stmt = select(ARInvoice).where(ARInvoice.id == invoice_id, ARInvoice.organization_id == principal.organization_id)
    if scope is not None:
        stmt = stmt.where(invoice_clause(scope))
    row = db.scalar(stmt)
    if not row:
        raise HTTPException(status_code=404, detail="Invoice not found")
    return invoice_view(db, row)


def issue_invoice(db: Session, invoice_id: str, expected_version: int, reason: str, principal: Principal, correlation_id: str | None, scope: AccessScope | None = None,
                  posting_date: date | None = None):
    stmt = select(ARInvoice).where(ARInvoice.id == invoice_id, ARInvoice.organization_id == principal.organization_id)
    if scope is not None:
        stmt = stmt.where(invoice_clause(scope))
    row = db.scalar(stmt)
    if not row:
        raise HTTPException(status_code=404, detail="Invoice not found")
    if row.version != expected_version:
        raise HTTPException(status_code=409, detail={"code": "version_conflict", "current_version": row.version})
    if row.status != "Draft":
        raise HTTPException(status_code=409, detail={"code": "invoice_not_draft"})
    row.status = "Issued"
    try:
        db.flush()
    except (StaleDataError, IntegrityError):
        db.rollback()
        raise HTTPException(status_code=409, detail={"code": "invoice_issue_conflict"}) from None
    audit(db, principal, "invoice.issued", "ar_invoice", row.id, {"reason": reason, "total": str(row.total)}, correlation_id)
    post_document(db, principal, "ar_invoice.issued", row, correlation_id, posting_date)
    db.commit()
    db.refresh(row)
    return invoice_view(db, row)


def create_receipt(db: Session, payload: ARReceiptCreate, principal: Principal, correlation_id: str | None, scope: AccessScope | None = None):
    customer = get_customer(db, payload.customer_id, principal.organization_id, scope)
    if customer.status != "Active":
        raise HTTPException(status_code=409, detail="Customer account is not active")
    receipt = ARReceipt(
        organization_id=principal.organization_id, customer_id=customer.id,
        currency=payload.currency, amount=money(payload.amount), received_date=payload.received_date,
        reference=payload.reference, method=payload.method, status="Recorded", created_by=principal.subject,
    )
    db.add(receipt)
    try:
        db.flush()
        applied = Decimal("0")
        for allocation in payload.allocations:
            invoice = db.scalar(select(ARInvoice).where(
                ARInvoice.id == allocation.invoice_id,
                ARInvoice.organization_id == principal.organization_id,
                ARInvoice.customer_id == customer.id,
            ).with_for_update())
            if not invoice:
                raise HTTPException(status_code=404, detail={"code": "invoice_not_found", "invoice_id": allocation.invoice_id})
            if invoice.currency != payload.currency:
                raise HTTPException(status_code=409, detail={"code": "currency_mismatch"})
            if invoice.status not in {"Issued", "Partially Paid"}:
                raise HTTPException(status_code=409, detail={"code": "invoice_not_receivable", "invoice_id": invoice.id})
            already_paid = amount_paid(db, invoice.id)
            credited = net_credit(db, invoice.id)
            if money(allocation.amount) > money(invoice.total - already_paid - credited):
                raise HTTPException(status_code=409, detail={"code": "allocation_exceeds_outstanding", "invoice_id": invoice.id})
            db.add(ARReceiptAllocation(receipt_id=receipt.id, invoice_id=invoice.id, amount=money(allocation.amount)))
            applied += money(allocation.amount)
            db.flush()
            invoice.status = settled_status(invoice.total, money(already_paid + allocation.amount), credited)
        audit(db, principal, "receipt.recorded", "ar_receipt", receipt.id, {
            "customer_id": customer.id, "currency": receipt.currency, "amount": str(receipt.amount),
            "applied_amount": str(money(applied)), "unapplied_amount": str(money(receipt.amount - applied)),
        }, correlation_id)
        post_document(db, principal, "ar_receipt.recorded", receipt, correlation_id, payload.posting_date)
        db.commit()
        db.refresh(receipt)
        return {
            "id": receipt.id, "organization_id": receipt.organization_id, "customer_id": receipt.customer_id,
            "currency": receipt.currency, "amount": receipt.amount, "received_date": receipt.received_date,
            "reference": receipt.reference, "method": receipt.method, "status": receipt.status,
            "applied_amount": money(applied), "unapplied_amount": money(receipt.amount - applied),
            "created_at": receipt.created_at, "created_by": receipt.created_by,
        }
    except HTTPException:
        db.rollback()
        raise
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail={"code": "receipt_allocation_conflict"}) from None


def update_draft_invoice(db: Session, invoice_id: str, payload, principal: Principal, correlation_id: str | None, scope: AccessScope | None = None):
    stmt = select(ARInvoice).where(ARInvoice.id == invoice_id, ARInvoice.organization_id == principal.organization_id)
    if scope is not None:
        stmt = stmt.where(invoice_clause(scope))
    row = db.scalar(stmt.with_for_update())
    if not row:
        raise HTTPException(status_code=404, detail="Invoice not found")
    if row.version != payload.expected_version:
        raise HTTPException(status_code=409, detail={"code": "version_conflict", "current_version": row.version})
    if row.status != "Draft":
        raise HTTPException(status_code=409, detail={"code": "invoice_not_editable", "status": row.status})
    subtotal = Decimal("0")
    tax_total = Decimal("0")
    prepared = []
    for item in payload.lines:
        net = money(item.quantity * item.unit_price)
        tax = money(item.tax_amount)
        subtotal += net
        tax_total += tax
        prepared.append((item, money(net + tax)))
    row.issue_date = payload.issue_date
    row.due_date = payload.due_date
    row.notes = payload.notes
    row.subtotal = money(subtotal)
    row.tax_total = money(tax_total)
    row.total = money(subtotal + tax_total)
    try:
        db.flush()
        db.query(ARInvoiceLine).filter(ARInvoiceLine.invoice_id == row.id).delete(synchronize_session=False)
        for item, line_total in prepared:
            db.add(ARInvoiceLine(
                invoice_id=row.id, description=item.description, quantity=item.quantity,
                unit_price=item.unit_price, tax_amount=money(item.tax_amount), line_total=line_total,
            ))
        audit(db, principal, "invoice.draft_updated", "ar_invoice", row.id, {
            "version": row.version, "line_count": len(prepared), "total": str(row.total)
        }, correlation_id)
        db.commit()
        db.refresh(row)
        return invoice_view(db, row)
    except (StaleDataError, IntegrityError):
        db.rollback()
        raise HTTPException(status_code=409, detail={"code": "invoice_update_conflict"}) from None


def allocate_unapplied_receipt(db: Session, receipt_id: str, invoice_id: str, amount: Decimal,
                               principal: Principal, correlation_id: str | None, scope: AccessScope | None = None):
    stmt = select(ARReceipt).where(ARReceipt.id == receipt_id, ARReceipt.organization_id == principal.organization_id)
    if scope is not None:
        stmt = stmt.where(receipt_clause(scope))
    receipt = db.scalar(stmt.with_for_update())
    if not receipt:
        raise HTTPException(status_code=404, detail="Receipt not found")
    if receipt.status != "Recorded":
        raise HTTPException(status_code=409, detail={"code": "receipt_not_allocatable"})
    invoice_stmt = select(ARInvoice).where(
        ARInvoice.id == invoice_id, ARInvoice.organization_id == principal.organization_id,
        ARInvoice.customer_id == receipt.customer_id,
    )
    if scope is not None:
        invoice_stmt = invoice_stmt.where(invoice_clause(scope))  # an invoice outside the data scope is not found
    invoice = db.scalar(invoice_stmt.with_for_update())
    if not invoice:
        raise HTTPException(status_code=404, detail={"code": "invoice_not_found"})
    if invoice.currency != receipt.currency:
        raise HTTPException(status_code=409, detail={"code": "currency_mismatch"})
    if invoice.status not in {"Issued", "Partially Paid"}:
        raise HTTPException(status_code=409, detail={"code": "invoice_not_receivable"})
    outstanding_receipt = receipt_unapplied(db, receipt)
    amount = money(amount)
    if amount <= 0 or amount > outstanding_receipt:
        raise HTTPException(status_code=409, detail={"code": "allocation_exceeds_unapplied_receipt",
                                                      "unapplied_amount": str(outstanding_receipt)})
    already_paid = amount_paid(db, invoice.id)
    credited = net_credit(db, invoice.id)
    if amount > money(invoice.total - already_paid - credited):
        raise HTTPException(status_code=409, detail={"code": "allocation_exceeds_outstanding",
                                                      "outstanding_amount": str(money(invoice.total - already_paid - credited))})
    existing = db.scalar(select(ARReceiptAllocation).where(
        ARReceiptAllocation.receipt_id == receipt.id, ARReceiptAllocation.invoice_id == invoice.id
    ))
    if existing:
        existing.amount = money(existing.amount + amount)
    else:
        db.add(ARReceiptAllocation(receipt_id=receipt.id, invoice_id=invoice.id, amount=amount))
    invoice.status = settled_status(invoice.total, money(already_paid + amount), credited)
    audit(db, principal, "receipt.reallocated", "ar_receipt", receipt.id, {
        "invoice_id": invoice.id, "amount": str(amount),
        "remaining_unapplied": str(money(outstanding_receipt - amount))
    }, correlation_id)
    try:
        db.commit()
        db.refresh(receipt)
    except (StaleDataError, IntegrityError):
        db.rollback()
        raise HTTPException(status_code=409, detail={"code": "receipt_allocation_conflict"}) from None
    return {
        "receipt_id": receipt.id, "invoice_id": invoice.id, "allocated_amount": str(amount),
        "remaining_unapplied": str(money(outstanding_receipt - amount)), "invoice_status": invoice.status
    }
