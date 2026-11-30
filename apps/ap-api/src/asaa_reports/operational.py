"""Dedicated, role-restricted operational reports: headcount, payroll summary and project status.

Each endpoint needs its own source read permission (never broader than the record APIs) and narrows to the caller's data scope.
Money is per currency and never converted. Payroll summary exposes closed-run totals only (no per-employee amounts) and needs
`payroll:accounting:read`. Every response carries lineage (sources) and generation time.
"""
from collections import defaultdict
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from asaa_ap.database import get_db
from asaa_ap.security import Principal, require_permission
from asaa_delivery.api import engagement_clause
from asaa_delivery.models import Engagement, Milestone
from asaa_governance.scope import AccessScope, require_scoped_permission
from asaa_people.models import Employee, PayrollEntry, PayrollPeriod, PayrollRun
from asaa_people.scoping import employee_clause, payroll_entry_clause

router = APIRouter(prefix="/api/v1/reports", tags=["Reports"])
Db = Annotated[Session, Depends(get_db)]


def envelope(sources: list[str], data: dict) -> dict:
    return {"generated_at": datetime.now(timezone.utc).isoformat(), "sources": sources, "data": data}


@router.get("/headcount")
def headcount_report(db: Db, principal: Annotated[Principal, Depends(require_permission("hr:employee:read"))],
                     scope: Annotated[AccessScope, Depends(require_scoped_permission("hr:employee:read"))]):
    org = principal.organization_id
    where = (Employee.organization_id == org, employee_clause(scope, org))
    by_status = dict(db.execute(select(Employee.status, func.count()).where(*where).group_by(Employee.status)).all())
    by_type = dict(db.execute(select(Employee.employment_type, func.count()).where(*where).group_by(Employee.employment_type)).all())
    return envelope(["hr_employees"], {"total": sum(by_status.values()), "by_status": by_status, "by_employment_type": by_type,
                                       "note": "Headcount only. Compensation and payroll are intentionally excluded."})


@router.get("/payroll-summary")
def payroll_summary_report(db: Db, principal: Annotated[Principal, Depends(require_permission("payroll:accounting:read"))],
                           scope: Annotated[AccessScope, Depends(require_scoped_permission("payroll:accounting:read"))]):
    org = principal.organization_id
    rows = db.execute(select(PayrollPeriod.period_code, PayrollRun.currency, func.count(func.distinct(PayrollRun.id)), func.count(PayrollEntry.id),
                             func.sum(PayrollEntry.gross_amount), func.sum(PayrollEntry.deduction_total), func.sum(PayrollEntry.net_amount))
                      .select_from(PayrollRun).join(PayrollPeriod, PayrollPeriod.id == PayrollRun.period_id).join(PayrollEntry, PayrollEntry.run_id == PayrollRun.id)
                      .where(PayrollRun.organization_id == org, PayrollRun.status == "Closed", payroll_entry_clause(scope, org))
                      .group_by(PayrollPeriod.period_code, PayrollRun.currency).order_by(PayrollPeriod.period_code)).all()
    q = lambda v: str(Decimal(v or 0).quantize(Decimal("0.01")))  # noqa: E731
    periods = [{"period": p, "currency": c, "runs": n, "entries": e, "gross": q(g), "deductions": q(d), "net": q(nt)} for p, c, n, e, g, d, nt in rows]
    return envelope(["payroll_runs", "payroll_periods", "payroll_entries"], {
        "closed_periods": periods, "note": "Closed runs only, totals per period and currency. No per-employee amounts, journals, tax or statutory figures."})


@router.get("/project-status")
def project_status_report(db: Db, principal: Annotated[Principal, Depends(require_permission("delivery:engagement:read"))],
                          scope: Annotated[AccessScope, Depends(require_scoped_permission("delivery:engagement:read"))], as_of: date | None = None):
    org = principal.organization_id
    as_of = as_of or datetime.now(timezone.utc).date()
    clause = engagement_clause(scope)
    by_status = dict(db.execute(select(Engagement.status, func.count()).where(Engagement.organization_id == org, clause).group_by(Engagement.status)).all())
    budget: dict = defaultdict(lambda: Decimal(0))
    for currency, amount in db.execute(select(Engagement.currency, Engagement.budget_amount).where(Engagement.organization_id == org, clause, Engagement.budget_amount.is_not(None))).all():
        budget[currency or "UNSPECIFIED"] += Decimal(amount)
    ms_scope = Milestone.engagement_id.in_(select(Engagement.id).where(Engagement.organization_id == org, clause))
    ms_by_status = dict(db.execute(select(Milestone.status, func.count()).where(Milestone.organization_id == org, ms_scope).group_by(Milestone.status)).all())
    overdue = db.scalar(select(func.count()).where(Milestone.organization_id == org, ms_scope, Milestone.due_date < as_of, Milestone.status.in_(["Planned", "In Progress"]))) or 0
    return envelope(["dlv_engagements", "dlv_milestones"], {
        "as_of": as_of.isoformat(), "engagements_by_status": by_status, "budget_by_currency": {c: str(v.quantize(Decimal("0.01"))) for c, v in budget.items()},
        "milestones_by_status": ms_by_status, "overdue_open_milestones": overdue,
        "note": "As-of date is UTC unless supplied. Overdue counts milestones not yet delivered whose due date has passed."})
