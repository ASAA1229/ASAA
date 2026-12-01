"""Projects under delivery engagements and time-to-invoice generation.

A project belongs to one engagement (same customer and currency). Approved, billable time entries whose project_reference equals the
project code can be turned into a DRAFT receivables invoice at the project hourly rate. Maker-checker: the person who generates the
billing run cannot approve it; rejection voids the draft and releases the time. Each time entry can be billed once. Issuing the invoice
remains a separate receivables action; this module never posts or issues anything.
"""
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from asaa_ap import ar_service
from asaa_ap.database import get_db
from asaa_ap.models import ARCustomer, ARInvoice
from asaa_ap.schemas_ar import ARInvoiceCreate, ARInvoiceLineInput
from asaa_ap.security import Principal, require_permission
from asaa_delivery.api import CODE, audit, engagement_clause, flush_unique, iso, scoped
from asaa_delivery.models import Engagement, Project, ProjectBilledEntry, ProjectBillingRun
from asaa_governance.scope import AccessScope, require_scoped_permission
from asaa_workforce_finance.models import TimeEntry, Timesheet

router = APIRouter(prefix="/api/v1/delivery", tags=["Service Delivery"])
Db = Annotated[Session, Depends(get_db)]
Corr = Annotated[str | None, Header()]
PROJECT_TRANSITIONS = {"Draft": {"Active"}, "Active": {"Closed"}, "Closed": set()}


def now() -> datetime:
    return datetime.now(timezone.utc)


class ProjectIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    code: str = Field(pattern=CODE)
    name: str = Field(min_length=3, max_length=200)
    engagement_id: str = Field(min_length=1, max_length=36)
    manager_subject: str | None = Field(default=None, max_length=128)
    currency: str | None = Field(default=None, min_length=3, max_length=3)
    hourly_rate: Decimal | None = Field(default=None, ge=0, max_digits=18, decimal_places=2)
    description: str | None = Field(default=None, max_length=2000)
    budget_amount: Decimal | None = Field(default=None, ge=0, max_digits=18, decimal_places=2)
    priority: Literal["Low", "Medium", "High", "Critical"] = "Medium"
    start_date: date | None = None
    due_date: date | None = None

    @model_validator(mode="after")
    def dates_ordered(self):
        if self.start_date and self.due_date and self.due_date < self.start_date:
            raise ValueError("due_date cannot precede start_date")
        return self

    @field_validator("currency")
    @classmethod
    def upper(cls, value):
        return value.upper() if value else value


class ProjectStatusIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: Literal["Active", "Closed"]
    reason: str = Field(min_length=3, max_length=500)


class BillingRunIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    period_start: date
    period_end: date
    issue_date: date
    due_date: date
    invoice_number: str | None = Field(default=None, min_length=1, max_length=100)

    @model_validator(mode="after")
    def coherent(self):
        if self.period_end < self.period_start:
            raise ValueError("period_end cannot precede period_start")
        if self.due_date < self.issue_date:
            raise ValueError("due_date cannot precede issue_date")
        return self


class BillingReviewIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    decision: Literal["approve", "reject"]
    reason: str = Field(min_length=3, max_length=500)


def project_clause(scope: AccessScope):
    return Project.engagement_id.in_(select(Engagement.id).where(engagement_clause(scope)))


def dump_project(p: Project) -> dict:
    return {"id": p.id, "code": p.code, "name": p.name, "engagement_id": p.engagement_id, "manager_subject": p.manager_subject, "currency": p.currency,
            "hourly_rate": str(p.hourly_rate) if p.hourly_rate is not None else None, "status": p.status, "created_by": p.created_by,
            "description": p.description, "priority": p.priority, "start_date": iso(p.start_date), "due_date": iso(p.due_date), "archived": p.archived,
            "budget_amount": str(p.budget_amount) if p.budget_amount is not None else None}


def dump_run(r: ProjectBillingRun) -> dict:
    return {"id": r.id, "project_id": r.project_id, "invoice_id": r.invoice_id, "period_start": iso(r.period_start), "period_end": iso(r.period_end),
            "hours": str(r.hours), "hourly_rate": str(r.hourly_rate), "amount": str(r.amount), "status": r.status, "requested_by": r.requested_by,
            "reviewed_by": r.reviewed_by, "review_reason": r.review_reason}


def billable_entries(db: Session, org: str, project: Project, start: date, end: date):
    """Approved, billable, not-yet-billed time entries for the project within the work-date window."""
    billed = select(ProjectBilledEntry.time_entry_id)
    return db.scalars(select(TimeEntry).join(Timesheet, Timesheet.id == TimeEntry.timesheet_id)
                      .where(TimeEntry.organization_id == org, Timesheet.organization_id == org, Timesheet.status == "Approved",
                             TimeEntry.billable.is_(True), TimeEntry.project_reference == project.code,
                             TimeEntry.work_date >= start, TimeEntry.work_date <= end, TimeEntry.id.notin_(billed))
                      .order_by(TimeEntry.work_date, TimeEntry.id)).all()


def load_project(db: Session, project_id: str, principal: Principal, scope: AccessScope, lock: bool = True) -> Project:
    return scoped(db, Project, project_id, principal.organization_id, "Project", project_clause(scope), lock=lock)


@router.post("/projects", status_code=201)
def create_project(payload: ProjectIn, db: Db, principal: Annotated[Principal, Depends(require_permission("delivery:project:write"))], scope: Annotated[AccessScope, Depends(require_scoped_permission("delivery:project:write"))], x_correlation_id: Corr = None):
    eng = scoped(db, Engagement, payload.engagement_id, principal.organization_id, "Engagement", engagement_clause(scope), lock=False)
    if eng.status in {"Completed", "Cancelled"}:
        raise HTTPException(status_code=409, detail={"code": "engagement_closed"})
    currency = payload.currency or eng.currency
    if not currency:
        raise HTTPException(status_code=422, detail={"code": "currency_required"})
    if eng.currency and currency != eng.currency:
        raise HTTPException(status_code=422, detail={"code": "currency_differs_from_engagement"})
    row = Project(organization_id=principal.organization_id, code=payload.code, name=payload.name, engagement_id=eng.id, currency=currency,
                  manager_subject=payload.manager_subject or principal.subject, hourly_rate=payload.hourly_rate, status="Draft", description=payload.description, budget_amount=payload.budget_amount,
                  priority=payload.priority, start_date=payload.start_date, due_date=payload.due_date, created_by=principal.subject)
    db.add(row)
    flush_unique(db, "project_code_exists")
    audit(db, principal, "project.created", "dlv_project", row.id, {"code": row.code, "engagement_id": eng.id}, x_correlation_id)
    db.commit()
    return dump_project(row)


@router.get("/projects")
def list_projects(db: Db, principal: Annotated[Principal, Depends(require_permission("delivery:project:read"))], scope: Annotated[AccessScope, Depends(require_scoped_permission("delivery:project:read"))],
                  engagement_id: str | None = None, status: str | None = None, include_archived: bool = False):
    stmt = select(Project).where(Project.organization_id == principal.organization_id, project_clause(scope))
    if not include_archived:
        stmt = stmt.where(Project.archived.is_(False))
    if engagement_id:
        stmt = stmt.where(Project.engagement_id == engagement_id)
    if status:
        stmt = stmt.where(Project.status == status)
    return [dump_project(p) for p in db.scalars(stmt.order_by(Project.code).limit(500)).all()]


@router.get("/projects/{project_id}")
def get_project(project_id: str, db: Db, principal: Annotated[Principal, Depends(require_permission("delivery:project:read"))], scope: Annotated[AccessScope, Depends(require_scoped_permission("delivery:project:read"))]):
    row = load_project(db, project_id, principal, scope, lock=False)
    billed = db.execute(select(func.coalesce(func.sum(ProjectBillingRun.hours), 0), func.coalesce(func.sum(ProjectBillingRun.amount), 0))
                        .where(ProjectBillingRun.project_id == row.id, ProjectBillingRun.status != "Rejected")).one()
    return {**dump_project(row), "billed_hours": str(Decimal(str(billed[0]))), "billed_amount": str(Decimal(str(billed[1])))}


@router.post("/projects/{project_id}/status")
def change_project_status(project_id: str, payload: ProjectStatusIn, db: Db, principal: Annotated[Principal, Depends(require_permission("delivery:project:manage"))], scope: Annotated[AccessScope, Depends(require_scoped_permission("delivery:project:manage"))], x_correlation_id: Corr = None):
    row = load_project(db, project_id, principal, scope)
    if payload.status not in PROJECT_TRANSITIONS[row.status]:
        raise HTTPException(status_code=409, detail={"code": "invalid_transition", "from": row.status, "to": payload.status})
    if payload.status == "Active":
        if row.created_by == principal.subject:
            raise HTTPException(status_code=403, detail="The creator of a project cannot activate it")
        if db.get(Engagement, row.engagement_id).status != "Active":
            raise HTTPException(status_code=409, detail={"code": "engagement_not_active"})
    if payload.status == "Closed" and db.scalar(select(func.count()).select_from(ProjectBillingRun).where(ProjectBillingRun.project_id == row.id, ProjectBillingRun.status == "Pending Approval")):
        raise HTTPException(status_code=409, detail={"code": "billing_runs_pending"})
    previous, row.status = row.status, payload.status
    audit(db, principal, "project.status_changed", "dlv_project", row.id, {"from": previous, "to": payload.status, "reason": payload.reason}, x_correlation_id)
    db.commit()
    return dump_project(row)


@router.get("/projects/{project_id}/unbilled-time")
def unbilled_time(project_id: str, db: Db, principal: Annotated[Principal, Depends(require_permission("delivery:project:read"))], scope: Annotated[AccessScope, Depends(require_scoped_permission("delivery:project:read"))],
                  period_start: date | None = None, period_end: date | None = None):
    if "tms:timesheet:read:all" not in principal.permissions:
        raise HTTPException(status_code=403, detail="Forbidden")
    row = load_project(db, project_id, principal, scope, lock=False)
    entries = billable_entries(db, principal.organization_id, row, period_start or date.min, period_end or date.max)
    hours = sum((Decimal(str(e.hours)) for e in entries), Decimal("0"))
    return {"project_id": row.id, "entries": len(entries), "hours": str(hours),
            "amount": str(ar_service.money(hours * row.hourly_rate)) if row.hourly_rate is not None else None}


@router.post("/projects/{project_id}/billing-runs", status_code=201)
def create_billing_run(project_id: str, payload: BillingRunIn, db: Db, principal: Annotated[Principal, Depends(require_permission("delivery:project:bill"))], scope: Annotated[AccessScope, Depends(require_scoped_permission("delivery:project:bill"))], x_correlation_id: Corr = None):
    """Generate a draft invoice from approved billable time. Also needs ar:invoice:write (it creates an AR invoice) and timesheet read-all."""
    if "ar:invoice:write" not in principal.permissions or "tms:timesheet:read:all" not in principal.permissions:
        raise HTTPException(status_code=403, detail="Forbidden")
    org = principal.organization_id
    project = load_project(db, project_id, principal, scope)
    if project.status != "Active":
        raise HTTPException(status_code=409, detail={"code": "project_not_active"})
    if project.hourly_rate is None or project.hourly_rate <= 0:
        raise HTTPException(status_code=409, detail={"code": "project_has_no_rate"})
    eng = db.get(Engagement, project.engagement_id)
    customer = db.scalar(select(ARCustomer).where(ARCustomer.id == eng.customer_id, ARCustomer.organization_id == org))
    if not customer or customer.status != "Active":
        raise HTTPException(status_code=409, detail={"code": "customer_not_active"})
    entries = billable_entries(db, org, project, payload.period_start, payload.period_end)
    hours = sum((Decimal(str(e.hours)) for e in entries), Decimal("0"))
    if not entries or hours <= 0:
        raise HTTPException(status_code=409, detail={"code": "no_billable_time"})
    amount = ar_service.money(hours * project.hourly_rate)
    run = ProjectBillingRun(organization_id=org, project_id=project.id, period_start=payload.period_start, period_end=payload.period_end, hours=hours,
                            hourly_rate=project.hourly_rate, amount=amount, status="Pending Approval", requested_by=principal.subject)
    db.add(run)
    db.flush()
    run_id = run.id
    for e in entries:
        db.add(ProjectBilledEntry(organization_id=org, billing_run_id=run_id, time_entry_id=e.id))
    try:
        db.flush()  # the unique time_entry_id constraint rejects a concurrent run billing the same time
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail={"code": "time_already_billed"}) from None
    line = ARInvoiceLineInput(description=f"{project.name} ({project.code}): billable time {payload.period_start} to {payload.period_end}", quantity=hours, unit_price=project.hourly_rate, tax_amount=Decimal("0"))
    invoice = ar_service.create_invoice(db, ARInvoiceCreate(customer_id=customer.id, invoice_number=payload.invoice_number, currency=project.currency, issue_date=payload.issue_date,
                                                           due_date=payload.due_date, notes=f"Generated from approved time for project {project.code}; draft pending billing approval",
                                                           lines=[line]), principal, x_correlation_id, scope=None)
    run = db.get(ProjectBillingRun, run_id)
    run.invoice_id = invoice["id"]
    audit(db, principal, "project.billing_run_created", "dlv_billing_run", run.id, {"project_id": project.id, "invoice_id": invoice["id"], "hours": str(hours), "amount": str(amount)}, x_correlation_id)
    db.commit()
    return dump_run(run)


@router.get("/projects/{project_id}/billing-runs")
def list_billing_runs(project_id: str, db: Db, principal: Annotated[Principal, Depends(require_permission("delivery:project:read"))], scope: Annotated[AccessScope, Depends(require_scoped_permission("delivery:project:read"))]):
    row = load_project(db, project_id, principal, scope, lock=False)
    return [dump_run(r) for r in db.scalars(select(ProjectBillingRun).where(ProjectBillingRun.project_id == row.id).order_by(ProjectBillingRun.created_at.desc())).all()]


@router.post("/billing-runs/{run_id}/review")
def review_billing_run(run_id: str, payload: BillingReviewIn, db: Db, principal: Annotated[Principal, Depends(require_permission("delivery:project:bill:approve"))], scope: Annotated[AccessScope, Depends(require_scoped_permission("delivery:project:bill:approve"))], x_correlation_id: Corr = None):
    org = principal.organization_id
    run = db.scalar(select(ProjectBillingRun).where(ProjectBillingRun.id == run_id, ProjectBillingRun.organization_id == org).with_for_update())
    if not run:
        raise HTTPException(status_code=404, detail="Billing run not found")
    load_project(db, run.project_id, principal, scope, lock=False)  # outside the data scope the answer is 404
    if run.status != "Pending Approval":
        raise HTTPException(status_code=409, detail={"code": "billing_run_not_pending", "status": run.status})
    if run.requested_by == principal.subject:
        raise HTTPException(status_code=403, detail="The person who generated a billing run cannot review it")
    if payload.decision == "approve":
        run.status = "Approved"
    else:
        run.status = "Rejected"
        for be in db.scalars(select(ProjectBilledEntry).where(ProjectBilledEntry.billing_run_id == run.id)).all():
            db.delete(be)  # releases the time so it can be billed again
        invoice = db.get(ARInvoice, run.invoice_id) if run.invoice_id else None
        if invoice and invoice.status == "Draft":
            invoice.status = "Void"
    run.reviewed_by, run.reviewed_at, run.review_reason = principal.subject, now(), payload.reason
    audit(db, principal, "project.billing_run_reviewed", "dlv_billing_run", run.id, {"decision": payload.decision, "invoice_id": run.invoice_id, "reason": payload.reason}, x_correlation_id)
    db.commit()
    return dump_run(run)
