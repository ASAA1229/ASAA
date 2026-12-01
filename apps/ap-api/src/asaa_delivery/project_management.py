"""Project management on top of delivery projects: editing, archive, members, attachments, progress overview, the work dashboard and
the utilization report. Milestones and their completion (deliver, independent client acceptance) live on the project's engagement.

Progress is the share of non-cancelled tasks that are Completed. A project is overdue when it is not Closed/archived and past its due
date. Utilization capacity is working weekdays x daily_hours (an assumption passed in, default 8; holidays and leave are not netted).
"""
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from asaa_ap.database import get_db
from asaa_ap.security import Principal, require_permission
from asaa_ap.procurement_models import PurchaseRequest
from asaa_payables.models import PurchaseOrder
from asaa_attendance.models import Holiday
from asaa_ap.config import get_settings
from asaa_delivery import reminders
from asaa_delivery.api import audit, iso
from asaa_delivery.models import Attachment, Engagement, Milestone, Project, ProjectBillingRun, ProjectMember, Task
from asaa_delivery.projects import dump_project, load_project, project_clause
from asaa_delivery.tasks import AttachmentIn, OPEN, Priority, dump_attachment, hrs, today
from asaa_identity.models import IdentitySubjectLink
from asaa_people.models import LeaveRequest
from asaa_governance.scope import AccessScope, require_scoped_permission
from asaa_workforce_finance.models import ExpenseClaim, TimeEntry, Timesheet

router = APIRouter(prefix="/api/v1/delivery", tags=["Project Management"])
Db = Annotated[Session, Depends(get_db)]
Corr = Annotated[str | None, Header()]
Read = Annotated[Principal, Depends(require_permission("delivery:project:read"))]
ReadScope = Annotated[AccessScope, Depends(require_scoped_permission("delivery:project:read"))]
Write = Annotated[Principal, Depends(require_permission("delivery:project:write"))]
WriteScope = Annotated[AccessScope, Depends(require_scoped_permission("delivery:project:write"))]
Manage = Annotated[Principal, Depends(require_permission("delivery:project:manage"))]
ManageScope = Annotated[AccessScope, Depends(require_scoped_permission("delivery:project:manage"))]


class ProjectPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str | None = Field(default=None, min_length=3, max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    priority: Priority | None = None
    manager_subject: str | None = Field(default=None, min_length=1, max_length=128)
    start_date: date | None = None
    due_date: date | None = None
    budget_amount: Decimal | None = Field(default=None, ge=0, max_digits=18, decimal_places=2)
    hourly_rate: Decimal | None = Field(default=None, ge=0, max_digits=18, decimal_places=2)


class ArchiveIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    archived: bool
    reason: str = Field(min_length=3, max_length=500)


class MemberIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    subject: str = Field(min_length=1, max_length=128)
    role: str = Field(default="Member", min_length=2, max_length=60)


def overdue_project(p: Project, on: date) -> bool:
    return not p.archived and p.status != "Closed" and p.due_date is not None and p.due_date < on


def progress(db: Session, project_id: str) -> dict:
    rows = dict(db.execute(select(Task.status, func.count()).where(Task.project_id == project_id).group_by(Task.status)).all())
    live = sum(v for k, v in rows.items() if k != "Cancelled")
    pct = round(100 * rows.get("Completed", 0) / live, 1) if live else 0.0
    return {"tasks_by_status": rows, "progress_pct": pct}


@router.patch("/projects/{project_id}")
def update_project(project_id: str, payload: ProjectPatch, db: Db, principal: Write, scope: WriteScope, x_correlation_id: Corr = None):
    row = load_project(db, project_id, principal, scope)
    changes = {k: getattr(payload, k) for k in payload.model_fields_set}
    if not changes:
        raise HTTPException(status_code=422, detail={"code": "no_changes"})
    for required in ("name", "priority", "manager_subject"):
        if required in changes and changes[required] is None:
            raise HTTPException(status_code=422, detail={"code": f"{required}_required"})
    if row.archived or row.status == "Closed":
        raise HTTPException(status_code=409, detail={"code": "project_closed_or_archived"})
    start, due = changes.get("start_date", row.start_date), changes.get("due_date", row.due_date)
    if start and due and due < start:
        raise HTTPException(status_code=422, detail={"code": "due_before_start"})
    if "manager_subject" in changes and "delivery:project:manage" not in principal.permissions:
        raise HTTPException(status_code=403, detail="Changing the project manager needs delivery:project:manage")
    if "hourly_rate" in changes:
        if "delivery:project:manage" not in principal.permissions:
            raise HTTPException(status_code=403, detail="Changing the project rate needs delivery:project:manage")
        if changes["hourly_rate"] is None:
            raise HTTPException(status_code=422, detail={"code": "hourly_rate_required"})
        if db.scalar(select(func.count()).select_from(ProjectBillingRun).where(ProjectBillingRun.project_id == row.id, ProjectBillingRun.status == "Pending Approval")):
            raise HTTPException(status_code=409, detail={"code": "billing_runs_pending"})  # a pending run was priced at the old rate
    before = {k: (str(getattr(row, k)) if getattr(row, k) is not None else None) for k in changes}
    for k, v in changes.items():
        setattr(row, k, v)
    audit(db, principal, "project.updated", "dlv_project", row.id, {"before": before, "after": {k: (str(v) if v is not None else None) for k, v in changes.items()}}, x_correlation_id)
    if "hourly_rate" in changes:
        audit(db, principal, "project.rate_changed", "dlv_project", row.id, {"from": before["hourly_rate"], "to": str(changes["hourly_rate"])}, x_correlation_id)
    db.commit()
    return dump_project(row)


@router.post("/projects/{project_id}/archive")
def archive_project(project_id: str, payload: ArchiveIn, db: Db, principal: Manage, scope: ManageScope, x_correlation_id: Corr = None):
    row = load_project(db, project_id, principal, scope)
    if payload.archived:
        if row.status == "Active":
            raise HTTPException(status_code=409, detail={"code": "close_project_before_archive"})
        if db.scalar(select(func.count()).select_from(Task).where(Task.project_id == row.id, Task.status.in_(OPEN))):
            raise HTTPException(status_code=409, detail={"code": "open_tasks_exist"})
    row.archived = payload.archived
    audit(db, principal, "project.archived" if payload.archived else "project.unarchived", "dlv_project", row.id, {"reason": payload.reason}, x_correlation_id)
    db.commit()
    return dump_project(row)


@router.get("/projects/{project_id}/overview")
def project_overview(project_id: str, db: Db, principal: Read, scope: ReadScope):
    row = load_project(db, project_id, principal, scope, lock=False)
    on = today(db, principal.organization_id)
    milestones = db.scalars(select(Milestone).where(Milestone.engagement_id == row.engagement_id).order_by(Milestone.due_date)).all()
    hours = db.execute(select(func.coalesce(func.sum(Task.estimated_hours), 0)).where(Task.project_id == row.id, Task.status != "Cancelled")).scalar_one()
    actual = db.scalar(select(func.coalesce(func.sum(TimeEntry.hours), 0)).join(Timesheet, Timesheet.id == TimeEntry.timesheet_id)
                       .where(TimeEntry.organization_id == row.organization_id, Timesheet.status == "Approved", TimeEntry.project_reference == row.code))
    overdue_tasks = db.scalar(select(func.count()).select_from(Task).where(Task.project_id == row.id, Task.status.in_(OPEN), Task.due_date < on))
    members = [{"subject": row.manager_subject, "role": "Manager"}] + [
        {"subject": m.subject, "role": m.role} for m in db.scalars(select(ProjectMember).where(ProjectMember.project_id == row.id).order_by(ProjectMember.subject)).all()]
    return {**dump_project(row), **progress(db, row.id), "overdue": overdue_project(row, on), "overdue_tasks": overdue_tasks, "estimated_hours": hrs(hours),
            "actual_hours": hrs(actual), "members": members,
            "milestones": [{"id": m.id, "title": m.title, "due_date": iso(m.due_date), "status": m.status, "complete": m.status == "Accepted",
                            "overdue": m.status != "Accepted" and m.due_date < on} for m in milestones]}


@router.get("/projects/{project_id}/budget")
def project_budget(project_id: str, db: Db, principal: Read, scope: ReadScope):
    """Budget against spend in the project currency: approved expense claims, approved purchase requests (estimated totals) and approved time
    at the project rate. Items in another currency are counted, not converted. Time needs timesheet read-all; without it that line is omitted."""
    row = load_project(db, project_id, principal, scope, lock=False)
    org = principal.organization_id
    q = Decimal("0.01")
    expenses = db.execute(select(func.coalesce(func.sum(ExpenseClaim.amount), 0), func.count()).where(
        ExpenseClaim.organization_id == org, ExpenseClaim.project_reference == row.code, ExpenseClaim.currency == row.currency,
        ExpenseClaim.status.in_(("Approved", "Reimbursement Recorded")))).one()
    # An order supersedes the request it came from: committed = approved/issued/closed orders + approved requests that have no live order yet.
    pr_ids = select(PurchaseRequest.id).where(PurchaseRequest.organization_id == org, PurchaseRequest.project_reference == row.code)
    live = ("Approved", "Issued", "Closed")
    orders = db.execute(select(func.coalesce(func.sum(PurchaseOrder.total), 0), func.count()).where(
        PurchaseOrder.organization_id == org, PurchaseOrder.purchase_request_id.in_(pr_ids), PurchaseOrder.currency == row.currency, PurchaseOrder.status.in_(live))).one()
    ordered_prs = select(PurchaseOrder.purchase_request_id).where(PurchaseOrder.organization_id == org, PurchaseOrder.purchase_request_id.is_not(None), PurchaseOrder.status.in_(live))
    purchases = db.execute(select(func.coalesce(func.sum(PurchaseRequest.estimated_total), 0), func.count()).where(
        PurchaseRequest.organization_id == org, PurchaseRequest.project_reference == row.code, PurchaseRequest.currency == row.currency,
        PurchaseRequest.status == "Approved", PurchaseRequest.id.notin_(ordered_prs))).one()
    other = (db.scalar(select(func.count()).select_from(ExpenseClaim).where(ExpenseClaim.organization_id == org, ExpenseClaim.project_reference == row.code,
                                                                           ExpenseClaim.currency != row.currency, ExpenseClaim.status.in_(("Approved", "Reimbursement Recorded")))) or 0) + (
        db.scalar(select(func.count()).select_from(PurchaseRequest).where(PurchaseRequest.organization_id == org, PurchaseRequest.project_reference == row.code,
                                                                          PurchaseRequest.currency != row.currency, PurchaseRequest.status == "Approved")) or 0) + (
        db.scalar(select(func.count()).select_from(PurchaseOrder).where(PurchaseOrder.organization_id == org, PurchaseOrder.purchase_request_id.in_(pr_ids),
                                                                       PurchaseOrder.currency != row.currency, PurchaseOrder.status.in_(live))) or 0)
    lines = {"expenses": Decimal(str(expenses[0])).quantize(q), "purchase_orders": Decimal(str(orders[0])).quantize(q), "purchase_requests": Decimal(str(purchases[0])).quantize(q)}
    if "tms:timesheet:read:all" in principal.permissions and row.hourly_rate is not None:
        hours = db.scalar(select(func.coalesce(func.sum(TimeEntry.hours), 0)).join(Timesheet, Timesheet.id == TimeEntry.timesheet_id).where(
            TimeEntry.organization_id == org, Timesheet.status == "Approved", TimeEntry.project_reference == row.code))
        lines["time_at_project_rate"] = (Decimal(str(hours)) * row.hourly_rate).quantize(q)
    actual = lines["expenses"] + lines.get("time_at_project_rate", Decimal("0"))
    committed = lines["purchase_orders"] + lines["purchase_requests"]
    spent = actual + committed
    budget = row.budget_amount
    return {"project_id": row.id, "currency": row.currency, "budget_amount": str(budget) if budget is not None else None, "lines": {k: str(v) for k, v in lines.items()},
            "actual": str(actual), "committed": str(committed), "total_spend": str(spent), "remaining": str(budget - spent) if budget is not None else None,
            "spend_pct": str(round(100 * spent / budget, 1)) if budget else None, "over_budget": budget is not None and spent > budget,
            "other_currency_items_not_converted": other}


@router.post("/projects/{project_id}/members", status_code=201)
def add_member(project_id: str, payload: MemberIn, db: Db, principal: Write, scope: WriteScope, x_correlation_id: Corr = None):
    row = load_project(db, project_id, principal, scope)
    if row.archived or row.status == "Closed":
        raise HTTPException(status_code=409, detail={"code": "project_closed_or_archived"})
    if payload.subject == row.manager_subject or db.scalar(select(ProjectMember.id).where(ProjectMember.project_id == row.id, ProjectMember.subject == payload.subject)):
        raise HTTPException(status_code=409, detail={"code": "already_a_member"})
    db.add(ProjectMember(organization_id=row.organization_id, project_id=row.id, subject=payload.subject, role=payload.role, added_by=principal.subject))
    audit(db, principal, "project.member_added", "dlv_project", row.id, {"subject": payload.subject, "role": payload.role}, x_correlation_id)
    db.commit()
    return {"project_id": row.id, "subject": payload.subject, "role": payload.role}


@router.delete("/projects/{project_id}/members/{subject}")
def remove_member(project_id: str, subject: str, db: Db, principal: Write, scope: WriteScope, x_correlation_id: Corr = None):
    row = load_project(db, project_id, principal, scope)
    member = db.scalar(select(ProjectMember).where(ProjectMember.project_id == row.id, ProjectMember.subject == subject))
    if not member:
        raise HTTPException(status_code=404, detail="Member not found")
    if db.scalar(select(func.count()).select_from(Task).where(Task.project_id == row.id, Task.assignee_subject == subject, Task.status.in_(OPEN))):
        raise HTTPException(status_code=409, detail={"code": "member_has_open_tasks"})
    db.delete(member)
    audit(db, principal, "project.member_removed", "dlv_project", row.id, {"subject": subject}, x_correlation_id)
    db.commit()
    return {"removed": subject}


@router.post("/projects/{project_id}/attachments", status_code=201)
def attach_to_project(project_id: str, payload: AttachmentIn, db: Db, principal: Write, scope: WriteScope, x_correlation_id: Corr = None):
    row = load_project(db, project_id, principal, scope, lock=False)
    att = Attachment(organization_id=row.organization_id, entity_type="project", entity_id=row.id, uploaded_by=principal.subject, **payload.model_dump())
    db.add(att)
    db.flush()
    audit(db, principal, "project.attachment_added", "dlv_project", row.id, {"attachment_id": att.id, "file_name": att.file_name}, x_correlation_id)
    db.commit()
    return dump_attachment(att)


@router.get("/projects/{project_id}/attachments")
def project_attachments(project_id: str, db: Db, principal: Read, scope: ReadScope):
    row = load_project(db, project_id, principal, scope, lock=False)
    return [dump_attachment(a) for a in db.scalars(select(Attachment).where(Attachment.entity_type == "project", Attachment.entity_id == row.id,
                                                                            Attachment.organization_id == row.organization_id).order_by(Attachment.uploaded_at)).all()]


@router.delete("/projects/{project_id}/attachments/{attachment_id}")
def remove_project_attachment(project_id: str, attachment_id: str, db: Db, principal: Write, scope: WriteScope, x_correlation_id: Corr = None):
    row = load_project(db, project_id, principal, scope, lock=False)
    att = db.scalar(select(Attachment).where(Attachment.id == attachment_id, Attachment.entity_type == "project", Attachment.entity_id == row.id,
                                             Attachment.organization_id == row.organization_id))
    if not att:
        raise HTTPException(status_code=404, detail="Attachment not found")
    db.delete(att)
    audit(db, principal, "project.attachment_removed", "dlv_project", row.id, {"attachment_id": attachment_id}, x_correlation_id)
    db.commit()
    return {"removed": attachment_id}


@router.get("/dashboard")
def work_dashboard(db: Db, principal: Read, scope: ReadScope):
    """Project progress, workload, task status, pending approvals and overdue work, limited to the caller's data scope. Approval counts
    appear only for approvers (a section the caller may not act on is omitted, not zeroed)."""
    org = principal.organization_id
    on = today(db, org)
    projects = db.scalars(select(Project).where(Project.organization_id == org, Project.archived.is_(False), project_clause(scope)).order_by(Project.code).limit(500)).all()
    ids = [p.id for p in projects]
    tasks = db.scalars(select(Task).where(Task.organization_id == org, Task.project_id.in_(ids))).all() if ids else []
    by_status: dict[str, int] = defaultdict(int)
    workload: dict[str, dict] = defaultdict(lambda: {"open_tasks": 0, "overdue_tasks": 0, "estimated_hours": Decimal("0")})
    overdue = []
    for t in tasks:
        by_status[t.status] += 1
        if t.status in OPEN:
            w = workload[t.assignee_subject or "(unassigned)"]
            w["open_tasks"] += 1
            w["estimated_hours"] += t.estimated_hours or Decimal("0")
            if t.due_date and t.due_date < on:
                w["overdue_tasks"] += 1
                overdue.append(t)
    overdue.sort(key=lambda t: (t.due_date, t.code))
    code = {p.id: p.code for p in projects}
    out = {"as_of": on.isoformat(),
           "projects": [{"id": p.id, "code": p.code, "name": p.name, "status": p.status, "priority": p.priority, "due_date": iso(p.due_date),
                         "overdue": overdue_project(p, on), **progress(db, p.id)} for p in projects],
           "task_status": {**{s: 0 for s in ("Pending", "In Progress", "Completed", "Cancelled")}, **by_status, "Overdue": len(overdue)},
           "overdue_tasks": [{"id": t.id, "code": t.code, "title": t.title, "project_code": code[t.project_id], "assignee_subject": t.assignee_subject,
                              "due_date": iso(t.due_date), "days_overdue": (on - t.due_date).days} for t in overdue[:50]],
           "workload": [{"assignee_subject": k, **{**v, "estimated_hours": hrs(v["estimated_hours"])}} for k, v in sorted(workload.items())],
           "pending_approvals": {}}
    if "delivery:project:bill:approve" in principal.permissions and ids:
        out["pending_approvals"]["billing_runs"] = db.scalar(select(func.count()).select_from(ProjectBillingRun).where(
            ProjectBillingRun.organization_id == org, ProjectBillingRun.project_id.in_(ids), ProjectBillingRun.status == "Pending Approval"))
    if "tms:timesheet:review" in principal.permissions and "tms:timesheet:read:all" in principal.permissions:
        out["pending_approvals"]["timesheets"] = db.scalar(select(func.count()).select_from(Timesheet).where(Timesheet.organization_id == org, Timesheet.status == "Submitted"))
    if "expense:claim:review" in principal.permissions:
        out["pending_approvals"]["expense_claims"] = db.scalar(select(func.count()).select_from(ExpenseClaim).where(ExpenseClaim.organization_id == org, ExpenseClaim.status == "Submitted"))
    return out


def weekdays(start: date, end: date) -> int:
    return sum(1 for i in range((end - start).days + 1) if (start + timedelta(days=i)).weekday() < 5)


@router.get("/reports/utilization")
def utilization(db: Db, principal: Read, scope: ReadScope, period_start: date, period_end: date, daily_hours: Annotated[Decimal, Query(gt=0, le=24)] = Decimal("8")):
    """Approved hours per person and per project for a window, with billable share and utilization against weekday capacity."""
    if "tms:timesheet:read:all" not in principal.permissions:
        raise HTTPException(status_code=403, detail="Forbidden")
    if period_end < period_start or (period_end - period_start).days > 366:
        raise HTTPException(status_code=422, detail={"code": "invalid_period", "message": "Window must be ordered and at most 366 days"})
    org = principal.organization_id
    codes = set(db.scalars(select(Project.code).where(Project.organization_id == org, project_clause(scope))).all())
    rows = db.execute(select(Timesheet.employee_subject, TimeEntry.project_reference, TimeEntry.billable, func.sum(TimeEntry.hours))
                      .join(Timesheet, Timesheet.id == TimeEntry.timesheet_id)
                      .where(TimeEntry.organization_id == org, Timesheet.organization_id == org, Timesheet.status == "Approved",
                             TimeEntry.work_date >= period_start, TimeEntry.work_date <= period_end)
                      .group_by(Timesheet.employee_subject, TimeEntry.project_reference, TimeEntry.billable)).all()
    people: dict[str, dict] = defaultdict(lambda: {"total": Decimal("0"), "billable": Decimal("0")})
    projects: dict[str, Decimal] = defaultdict(lambda: Decimal("0"))
    for subject, ref, billable, hours in rows:
        if scope.unrestricted is False and ref not in codes:
            continue  # time on projects outside the caller's data scope is not disclosed
        h = Decimal(str(hours))
        people[subject]["total"] += h
        if billable:
            people[subject]["billable"] += h
        projects[ref or "(no project)"] += h
    gross_days = weekdays(period_start, period_end)
    holidays = {h for h in db.scalars(select(Holiday.holiday_date).where(Holiday.organization_id == org, Holiday.optional.is_(False),
                                                                          Holiday.holiday_date >= period_start, Holiday.holiday_date <= period_end)).all() if h.weekday() < 5}
    working = {period_start + timedelta(days=i) for i in range((period_end - period_start).days + 1)} - holidays
    working = {d for d in working if d.weekday() < 5}
    leave_days: dict[str, int] = {}
    if people:
        links = dict(db.execute(select(IdentitySubjectLink.subject, IdentitySubjectLink.employee_id).where(
            IdentitySubjectLink.organization_id == org, IdentitySubjectLink.subject.in_(list(people)))).all())
        leaves = db.execute(select(LeaveRequest.employee_id, LeaveRequest.start_date, LeaveRequest.end_date).where(
            LeaveRequest.organization_id == org, LeaveRequest.status == "Approved", LeaveRequest.employee_id.in_(list(links.values())),
            LeaveRequest.start_date <= period_end, LeaveRequest.end_date >= period_start)).all()
        by_employee: dict[str, set] = defaultdict(set)
        for emp, a, b in leaves:
            by_employee[emp] |= {a + timedelta(days=i) for i in range((min(b, period_end) - max(a, period_start)).days + 1)} & working  # overlapping leave counts once
        leave_days = {subject: len(by_employee.get(emp, ())) for subject, emp in links.items()}
    pct = lambda a, b: str(round(100 * a / b, 1)) if b else None  # noqa: E731
    rows_out = []
    for s_, v in sorted(people.items()):
        days = len(working) - leave_days.get(s_, 0)
        cap = Decimal(days) * daily_hours
        rows_out.append({"employee_subject": s_, "approved_hours": str(v["total"]), "billable_hours": str(v["billable"]), "billable_pct": pct(v["billable"], v["total"]),
                         "available_days": days, "leave_days": leave_days.get(s_, 0), "capacity_hours": str(cap), "utilization_pct": pct(v["total"], cap)})
    return {"period_start": period_start.isoformat(), "period_end": period_end.isoformat(), "weekdays": gross_days, "holiday_days": len(holidays),
            "capacity_hours_per_person": str(Decimal(len(working)) * daily_hours),
            "assumption": f"capacity = (weekdays - non-optional holidays - the person's approved leave weekdays) x {daily_hours} h; people without a linked employee record get no leave netting",
            "people": rows_out, "projects": [{"project_reference": k, "approved_hours": str(v)} for k, v in sorted(projects.items())]}


@router.post("/reminders/run")
def run_deadline_reminders(db: Db, principal: Manage, x_correlation_id: Corr = None, lead_days: Annotated[int | None, Query(ge=0, le=60)] = None, include_overdue: bool | None = None):
    """Queue due-soon and overdue reminders for this organization now (the scheduled job does the same for every organization). Idempotent per item per day."""
    settings = get_settings()
    result = reminders.run_reminders(db, principal.organization_id, settings.reminder_lead_days if lead_days is None else lead_days,
                                     settings.reminder_overdue_enabled if include_overdue is None else include_overdue)
    audit(db, principal, "project.reminders_run", "dlv_reminders", principal.organization_id, {"queued": result["queued"], "lead_days": result["lead_days"]}, x_correlation_id)
    db.commit()
    return result
