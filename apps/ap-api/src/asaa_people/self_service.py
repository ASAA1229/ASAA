"""Own records ("My work") and direct reports ("My team").

hr:leave:read and hr:leave:request cover every employee, so they are HR permissions. The permissions used here only reach the caller's own
employee record, or the people whose current employment record names the caller as manager. Everything else is reported as not found."""
from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from asaa_ap.database import get_db
from asaa_ap.org_time import business_today
from asaa_ap.security import Principal, require_permission
from asaa_governance.administration import OrganizationUnit
from asaa_identity.models import IdentitySubjectLink
from asaa_identity.runner import wake
from asaa_people.leave_policy import balance_for
from asaa_people.models import Employee, EmploymentRecord, LeaveRequest
from asaa_people.schemas import LeaveRequestCancel, LeaveRequestCreate, LeaveRequestReview
from asaa_people.workflows import cancel_leave_request, create_leave_request, review_leave_request
from asaa_workforce_finance.api import review_expense, review_timesheet
from asaa_workforce_finance.models import ExpenseClaim, Timesheet
from asaa_workforce_finance.schemas import ExpenseRead, ExpenseReview, TimesheetRead, TimesheetReview

router = APIRouter(prefix="/api/v1", tags=["My Work and Team"])
Db = Annotated[Session, Depends(get_db)]
Corr = Annotated[str | None, Header()]


def linked_employee(db: Session, principal: Principal) -> Employee | None:
    return db.scalar(select(Employee).join(IdentitySubjectLink, IdentitySubjectLink.employee_id == Employee.id).where(
        IdentitySubjectLink.organization_id == principal.organization_id, IdentitySubjectLink.subject == principal.subject,
        Employee.organization_id == principal.organization_id))


def own_employee(db: Session, principal: Principal) -> Employee:
    row = linked_employee(db, principal)
    if not row:
        raise HTTPException(status_code=409, detail={"code": "no_employee_link", "message": "Your sign-in is not linked to an employee record yet. Ask HR to link it."})
    return row


def current_record(day: date):
    return (EmploymentRecord.effective_from <= day, or_(EmploymentRecord.effective_to.is_(None), EmploymentRecord.effective_to >= day))


def reports_of(db: Session, principal: Principal) -> dict[str, tuple[Employee, EmploymentRecord]]:
    """People who report to the caller today. Someone who has left, or moved to another manager, is no longer included."""
    me = linked_employee(db, principal)
    if not me:
        return {}
    rows = db.execute(select(Employee, EmploymentRecord).join(EmploymentRecord, EmploymentRecord.employee_id == Employee.id).where(
        Employee.organization_id == principal.organization_id, EmploymentRecord.organization_id == principal.organization_id,
        EmploymentRecord.manager_employee_id == me.id, Employee.id != me.id, Employee.status != "Inactive",
        *current_record(business_today(db, principal.organization_id))).order_by(Employee.first_name, Employee.last_name)).all()
    return {employee.id: (employee, record) for employee, record in rows}


def report_subjects(db: Session, principal: Principal) -> dict[str, str]:
    """Sign-in subject -> name of each direct report, for records that are kept per sign-in (timesheets, expenses)."""
    team = reports_of(db, principal)
    links = db.scalars(select(IdentitySubjectLink).where(IdentitySubjectLink.organization_id == principal.organization_id,
                                                         IdentitySubjectLink.employee_id.in_(list(team)))).all()
    return {link.subject: full_name(team[link.employee_id][0]) for link in links}


def full_name(employee: Employee) -> str:
    return f"{employee.preferred_name or employee.first_name} {employee.last_name}"


def dump_leave(row: LeaveRequest, name: str | None = None) -> dict:
    out = {"id": row.id, "employee_id": row.employee_id, "leave_category": row.leave_category, "start_date": row.start_date, "end_date": row.end_date,
           "reason": row.reason, "status": row.status, "review_note": row.review_note, "created_at": row.created_at}
    return {**out, "employee_name": name} if name else out


# ---- my work -----------------------------------------------------------------------------------------------------------

@router.get("/my/profile")
def my_profile(db: Db, principal: Annotated[Principal, Depends(require_permission("hr:self:read"))]):
    employee = linked_employee(db, principal)
    if not employee:
        wake()  # an accepted invitation is linked by the background run; the first visit after signing in starts it
        return {"linked": False}
    org = principal.organization_id
    record = db.scalar(select(EmploymentRecord).where(EmploymentRecord.organization_id == org, EmploymentRecord.employee_id == employee.id,
                                                      *current_record(business_today(db, org))).order_by(EmploymentRecord.effective_from.desc()).limit(1))
    manager = db.scalar(select(Employee).where(Employee.organization_id == org, Employee.id == record.manager_employee_id)) if record and record.manager_employee_id else None
    unit = db.scalar(select(OrganizationUnit).where(OrganizationUnit.organization_id == org, OrganizationUnit.id == record.department_id)) if record and record.department_id else None
    return {"linked": True, "employee_id": employee.id, "name": full_name(employee), "employee_code": employee.employee_code, "work_email": employee.work_email,
            "employment_type": employee.employment_type, "status": employee.status, "hire_date": employee.hire_date, "time_zone": employee.time_zone,
            "position_title": record.position_title if record else None, "department": unit.name if unit else None, "manager": full_name(manager) if manager else None}


@router.get("/my/leave")
def my_leave(db: Db, principal: Annotated[Principal, Depends(require_permission("hr:leave:self"))], year: int | None = Query(default=None, ge=2000, le=2100)):
    employee = own_employee(db, principal)
    org = principal.organization_id
    year = year or business_today(db, org).year
    rows = db.scalars(select(LeaveRequest).where(LeaveRequest.organization_id == org, LeaveRequest.employee_id == employee.id).order_by(LeaveRequest.start_date.desc())).all()
    return {"year": year, "balances": balance_for(db, org, employee.id, year), "requests": [dump_leave(row) for row in rows]}


# The functions called below write the audit record.
@router.post("/my/leave-requests", status_code=201)
def request_my_leave(payload: LeaveRequestCreate, db: Db, principal: Annotated[Principal, Depends(require_permission("hr:leave:self"))], x_correlation_id: Corr = None):
    employee = own_employee(db, principal)
    created = create_leave_request(employee.id, payload, db, principal, x_correlation_id)
    return dump_leave(db.get(LeaveRequest, created["id"]))


@router.post("/my/leave-requests/{request_id}/cancel")
def cancel_my_leave(request_id: str, payload: LeaveRequestCancel, db: Db, principal: Annotated[Principal, Depends(require_permission("hr:leave:self"))], x_correlation_id: Corr = None):
    leave_of(db, principal, request_id, {own_employee(db, principal).id})
    cancel_leave_request(request_id, payload, db, principal, x_correlation_id)
    return dump_leave(db.get(LeaveRequest, request_id))


def leave_of(db: Session, principal: Principal, request_id: str, employee_ids: set[str]) -> LeaveRequest:
    row = db.scalar(select(LeaveRequest).where(LeaveRequest.id == request_id, LeaveRequest.organization_id == principal.organization_id))
    if not row or row.employee_id not in employee_ids:
        raise HTTPException(status_code=404, detail="Leave request not found")
    return row


# ---- my team -----------------------------------------------------------------------------------------------------------

@router.get("/team/members")
def team_members(db: Db, principal: Annotated[Principal, Depends(require_permission("hr:team:read"))]):
    return [{"employee_id": employee.id, "name": full_name(employee), "position_title": record.position_title, "work_email": employee.work_email,
             "status": employee.status, "time_zone": employee.time_zone} for employee, record in reports_of(db, principal).values()]


@router.get("/team/leave-requests")
def team_leave(db: Db, principal: Annotated[Principal, Depends(require_permission("hr:leave:review:team"))]):
    team = reports_of(db, principal)
    rows = db.scalars(select(LeaveRequest).where(LeaveRequest.organization_id == principal.organization_id, LeaveRequest.employee_id.in_(list(team)))
                      .order_by(LeaveRequest.start_date.desc()).limit(200)).all()
    return [dump_leave(row, full_name(team[row.employee_id][0])) for row in rows]


@router.post("/team/leave-requests/{request_id}/review")
def review_team_leave(request_id: str, payload: LeaveRequestReview, db: Db, principal: Annotated[Principal, Depends(require_permission("hr:leave:review:team"))], x_correlation_id: Corr = None):
    team = reports_of(db, principal)
    row = leave_of(db, principal, request_id, set(team))
    review_leave_request(request_id, payload, db, principal, x_correlation_id)
    return dump_leave(row, full_name(team[row.employee_id][0]))


@router.get("/team/timesheets", response_model=list[TimesheetRead])
def team_timesheets(db: Db, principal: Annotated[Principal, Depends(require_permission("tms:timesheet:review:team"))]):
    return db.scalars(select(Timesheet).where(Timesheet.organization_id == principal.organization_id, Timesheet.employee_subject.in_(list(report_subjects(db, principal))),
                                              Timesheet.status != "Draft").order_by(Timesheet.period_start.desc()).limit(200)).all()


@router.post("/team/timesheets/{timesheet_id}/review", response_model=TimesheetRead)
def review_team_timesheet(timesheet_id: str, payload: TimesheetReview, db: Db, principal: Annotated[Principal, Depends(require_permission("tms:timesheet:review:team"))], x_correlation_id: Corr = None):
    require_team_record(db, principal, Timesheet, timesheet_id, "Timesheet not found")
    return review_timesheet(timesheet_id, payload, db, principal, x_correlation_id)


@router.get("/team/expenses", response_model=list[ExpenseRead])
def team_expenses(db: Db, principal: Annotated[Principal, Depends(require_permission("expense:claim:review:team"))]):
    return db.scalars(select(ExpenseClaim).where(ExpenseClaim.organization_id == principal.organization_id, ExpenseClaim.employee_subject.in_(list(report_subjects(db, principal))),
                                                 ExpenseClaim.status != "Draft").order_by(ExpenseClaim.expense_date.desc()).limit(200)).all()


@router.post("/team/expenses/{claim_id}/review", response_model=ExpenseRead)
def review_team_expense(claim_id: str, payload: ExpenseReview, db: Db, principal: Annotated[Principal, Depends(require_permission("expense:claim:review:team"))], x_correlation_id: Corr = None):
    require_team_record(db, principal, ExpenseClaim, claim_id, "Expense claim not found")
    return review_expense(claim_id, payload, db, principal, x_correlation_id)


@router.get("/team/subjects")
def team_subjects(db: Db, principal: Annotated[Principal, Depends(require_permission("hr:team:read"))]):
    """Names for the sign-in ids that timesheets and expenses carry."""
    return report_subjects(db, principal)


def require_team_record(db: Session, principal: Principal, model, record_id: str, message: str) -> None:
    subject = db.scalar(select(model.employee_subject).where(model.id == record_id, model.organization_id == principal.organization_id))
    if subject is None or subject not in report_subjects(db, principal):
        raise HTTPException(status_code=404, detail=message)
