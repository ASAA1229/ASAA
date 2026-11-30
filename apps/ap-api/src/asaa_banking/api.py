"""Dummy-mode banking workflow (owner decision 2026-11-27): payment request, separate approval, limits, duplicate prevention, emergency
disable, simulated submission and dummy-data reset. Real banking is disabled: no real adapter exists and real mode cannot be activated here."""
import hashlib
from datetime import datetime, timezone
from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from asaa_ap.database import get_db
from asaa_ap.models import AuditEvent
from asaa_ap.security import Principal, require_permission
from asaa_banking.models import BankPayment, BankingSettings
from asaa_banking.provider import BankingProvider, resolve_banking_provider
from asaa_identity.provider import PermanentProviderError, TransientProviderError

router = APIRouter(prefix="/api/v1/banking", tags=["Banking (dummy mode)"])
Db = Annotated[Session, Depends(get_db)]
ENV = "dummy"
DEFAULT_LIMIT = Decimal("100000.00")


def get_banking_provider() -> BankingProvider:
    return resolve_banking_provider("dummy")


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SettingsWrite(Strict):
    transaction_limit: Decimal = Field(gt=0, max_digits=18, decimal_places=2)
    mode: str = Field(default="dummy")


class PaymentCreate(Strict):
    idempotency_key: str = Field(min_length=1, max_length=200)
    source_reference: str = Field(min_length=1, max_length=128)
    beneficiary_ref: str = Field(min_length=1, max_length=128)
    amount: Decimal = Field(gt=0, max_digits=18, decimal_places=2)
    currency: str = Field(pattern="^[A-Z]{3}$")


class Decision(Strict):
    reason: str | None = Field(default=None, max_length=300)


def _audit(db, principal, action, entity_type, entity_id, details, correlation_id):
    db.add(AuditEvent(organization_id=principal.organization_id, actor_id=principal.subject, action=action, entity_type=entity_type,
                      entity_id=entity_id, details=details, correlation_id=correlation_id))


def _settings(db, org) -> BankingSettings | None:
    return db.get(BankingSettings, org)


def dump(p: BankPayment) -> dict:
    return {"id": p.id, "environment": p.environment, "source_reference": p.source_reference, "beneficiary_ref": p.beneficiary_ref,
            "amount": str(p.amount), "currency": p.currency, "status": p.status, "requested_by": p.requested_by, "approved_by": p.approved_by,
            "provider_reference": p.provider_reference, "failure_reason": p.failure_reason, "created_at": p.created_at, "decided_at": p.decided_at}


def _require_enabled(db, org):
    s = _settings(db, org)
    if s and s.emergency_disabled:
        raise HTTPException(status_code=423, detail={"code": "banking_emergency_disabled"})
    return s


@router.get("/settings")
def get_settings_view(db: Db, principal: Annotated[Principal, Depends(require_permission("banking:settings:read"))]):
    s = _settings(db, principal.organization_id)
    return {"mode": ENV, "real_mode_available": False, "emergency_disabled": bool(s and s.emergency_disabled),
            "transaction_limit": str(s.transaction_limit if s else DEFAULT_LIMIT),
            "note": "Real banking is disabled until owner activation after investment; only the dummy simulator runs."}


@router.put("/settings")
def put_settings(payload: SettingsWrite, db: Db, principal: Annotated[Principal, Depends(require_permission("banking:settings:write"))],
                 x_correlation_id: Annotated[str | None, Header()] = None):
    if payload.mode != ENV:
        raise HTTPException(status_code=409, detail={"code": "real_banking_disabled", "message": "Real mode requires owner activation and is not available."})
    s = _settings(db, principal.organization_id)
    if s is None:
        s = BankingSettings(organization_id=principal.organization_id, transaction_limit=payload.transaction_limit, updated_by=principal.subject)
        db.add(s)
    s.transaction_limit, s.updated_by, s.updated_at = payload.transaction_limit, principal.subject, datetime.now(timezone.utc)
    _audit(db, principal, "banking.settings_updated", "banking_settings", principal.organization_id, {"transaction_limit": str(payload.transaction_limit)}, x_correlation_id)
    db.commit()
    return {"transaction_limit": str(s.transaction_limit), "mode": ENV}


def _set_disabled(db, principal, value, correlation_id):
    s = _settings(db, principal.organization_id)
    if s is None:
        s = BankingSettings(organization_id=principal.organization_id, transaction_limit=DEFAULT_LIMIT, updated_by=principal.subject)
        db.add(s)
    s.emergency_disabled, s.updated_by, s.updated_at = value, principal.subject, datetime.now(timezone.utc)
    _audit(db, principal, "banking.emergency_disabled" if value else "banking.emergency_enabled", "banking_settings", principal.organization_id, {}, correlation_id)
    db.commit()
    return {"emergency_disabled": value}


@router.post("/emergency-disable")
def emergency_disable(db: Db, principal: Annotated[Principal, Depends(require_permission("banking:emergency"))],
                      x_correlation_id: Annotated[str | None, Header()] = None):
    """Audited: banking.emergency_disabled."""
    return _set_disabled(db, principal, True, x_correlation_id)  # writes the audit event


@router.post("/emergency-enable")
def emergency_enable(db: Db, principal: Annotated[Principal, Depends(require_permission("banking:emergency"))],
                     x_correlation_id: Annotated[str | None, Header()] = None):
    """Audited: banking.emergency_enabled."""
    return _set_disabled(db, principal, False, x_correlation_id)


@router.post("/payments", status_code=201)
def request_payment(payload: PaymentCreate, db: Db, principal: Annotated[Principal, Depends(require_permission("banking:payment:request"))],
                    x_correlation_id: Annotated[str | None, Header()] = None):
    org = principal.organization_id
    s = _require_enabled(db, org)
    existing = db.scalar(select(BankPayment).where(BankPayment.organization_id == org, BankPayment.environment == ENV,
                                                   BankPayment.idempotency_key == payload.idempotency_key))
    if existing:
        return dump(existing)  # idempotent replay
    limit = s.transaction_limit if s else DEFAULT_LIMIT
    if payload.amount > limit:
        raise HTTPException(status_code=422, detail={"code": "transaction_limit_exceeded", "limit": str(limit)})
    dup = hashlib.sha256("|".join([payload.beneficiary_ref, payload.currency, str(payload.amount), payload.source_reference]).encode()).hexdigest()
    row = BankPayment(organization_id=org, environment=ENV, idempotency_key=payload.idempotency_key, duplicate_key=dup,
                      source_reference=payload.source_reference, beneficiary_ref=payload.beneficiary_ref, amount=payload.amount,
                      currency=payload.currency, requested_by=principal.subject)
    db.add(row)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail={"code": "duplicate_payment"}) from None
    _audit(db, principal, "banking.payment_requested", "banking_payment", row.id, {"amount": str(row.amount), "currency": row.currency, "environment": ENV}, x_correlation_id)
    db.commit()
    return dump(row)


def _load(db, principal, payment_id) -> BankPayment:
    row = db.get(BankPayment, payment_id)
    if row is None or row.organization_id != principal.organization_id:
        raise HTTPException(status_code=404, detail="Payment not found")
    if row.status != "PendingApproval":
        raise HTTPException(status_code=409, detail={"code": "payment_not_pending", "status": row.status})
    return row


@router.post("/payments/{payment_id}/approve")
def approve_payment(payment_id: str, db: Db, principal: Annotated[Principal, Depends(require_permission("banking:payment:approve"))],
                    provider: Annotated[BankingProvider, Depends(get_banking_provider)], x_correlation_id: Annotated[str | None, Header()] = None):
    _require_enabled(db, principal.organization_id)
    row = _load(db, principal, payment_id)
    if row.requested_by == principal.subject:
        raise HTTPException(status_code=403, detail={"code": "separate_approver_required"})
    row.approved_by, row.decided_at = principal.subject, datetime.now(timezone.utc)
    try:
        row.provider_reference = provider.submit_payment(row.id, row.amount, row.currency, row.beneficiary_ref)
        row.status = "Submitted"
    except (TransientProviderError, PermanentProviderError) as exc:
        row.status, row.failure_reason = "Failed", str(exc)[:300]
    _audit(db, principal, "banking.payment_approved" if row.status == "Submitted" else "banking.payment_failed", "banking_payment", row.id,
           {"status": row.status, "environment": ENV}, x_correlation_id)
    db.commit()
    return dump(row)


@router.post("/payments/{payment_id}/reject")
def reject_payment(payment_id: str, payload: Decision, db: Db, principal: Annotated[Principal, Depends(require_permission("banking:payment:approve"))],
                   x_correlation_id: Annotated[str | None, Header()] = None):
    row = _load(db, principal, payment_id)
    row.status, row.approved_by, row.failure_reason, row.decided_at = "Rejected", principal.subject, payload.reason, datetime.now(timezone.utc)
    _audit(db, principal, "banking.payment_rejected", "banking_payment", row.id, {"environment": ENV}, x_correlation_id)
    db.commit()
    return dump(row)


@router.get("/payments")
def list_payments(db: Db, principal: Annotated[Principal, Depends(require_permission("banking:payment:read"))],
                  status: str | None = Query(default=None, pattern="^(PendingApproval|Submitted|Rejected|Failed)$"), limit: int = Query(default=100, ge=1, le=500)):
    stmt = select(BankPayment).where(BankPayment.organization_id == principal.organization_id, BankPayment.environment == ENV)
    if status:
        stmt = stmt.where(BankPayment.status == status)
    return [dump(p) for p in db.scalars(stmt.order_by(BankPayment.created_at.desc()).limit(limit)).all()]


@router.post("/dummy/reset")
def reset_dummy_data(db: Db, principal: Annotated[Principal, Depends(require_permission("banking:dummy:reset"))],
                     x_correlation_id: Annotated[str | None, Header()] = None):
    """Delete this organization's dummy payments only. Real-environment rows (none exist in this release) are never touched."""
    result = db.execute(delete(BankPayment).where(BankPayment.organization_id == principal.organization_id, BankPayment.environment == ENV))
    _audit(db, principal, "banking.dummy_reset", "banking_payment", principal.organization_id, {"deleted": result.rowcount}, x_correlation_id)
    db.commit()
    return {"deleted": result.rowcount}
