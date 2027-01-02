"""Everything ASAA holds about one employee: where it is, what an export contains, and what an erasure does with it.

PARTS lists every table that belongs to a person. tests/test_privacy.py fails when a new table points at an employee and is missing here.

An erasure always clears the person's name, contact details, sign-in link and messages. What happens to the other records:
  * documents, employment, leave and attendance are deleted when the organization has set a retention period for them and it has passed since the
    person left. Without a period nothing is deleted, because ASAA cannot know what the law requires of the organization;
  * payroll, time and finance records are never deleted: totals, payments and the audit trail depend on them;
  * whatever stays is no longer linked to the name: the sign-in id is replaced by erased:<employee id>, and free text is cleared where no payment,
    purchase or shared work depends on it. The text that stays can still name the person. Part.still and OUTSIDE say where, so the preview, the
    outcome and the list for the person say it too;
  * the day the person left is kept, and nothing else of the employment history, for as long as other records wait for their retention period."""
import calendar
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import String, func, or_, select
from sqlalchemy.orm import Session

from asaa_ap.config import get_settings
from asaa_ap.database import Base
from asaa_ap.models import AuditEvent
from asaa_ap.org_time import business_today
from asaa_ap.procurement_models import PurchaseRequest, PurchaseRequestLine
from asaa_attendance.models import AttendanceCorrection, AttendanceRecord, RosterAssignment
from asaa_delivery.models import Attachment, ProjectMember, Task, TaskComment, WorkOrder
from asaa_identity.access import ACTIVE, OPEN, REMOVING
from asaa_identity.models import AccessRequest, IdentityAdoptionRequest, IdentitySubjectLink, IdentitySyncJob
from asaa_notifications.models import NotificationMessage, NotificationPreference
from asaa_people.models import (CompensationRecord, Employee, EmployeeAsset, EmployeeDocument, EmployeeExitCase, EmploymentRecord, LeaveRequest,
                                OnboardingAssignment, OnboardingTask, PayrollEntry, PayrollEntryLine, PayrollRun)
from asaa_privacy.models import LegalHold, PrivacyNoticeAcceptance, PrivacyRequest, RetentionPeriod
from asaa_registers.models import GovernedRecord
from asaa_workforce_finance.models import ExpenseClaim, TimeEntry, Timesheet

# category -> (label, may an erasure delete it?)
CATEGORIES = {"documents": ("Employee documents", True), "employment": ("Employment history, onboarding, assets and exit", True),
              "attendance": ("Leave and attendance", True), "payroll": ("Pay, payroll and timesheets", False), "finance": ("Expense claims and purchase requests", False)}
ERASED = "Erased"


@dataclass(frozen=True)
class Part:
    label: str
    model: type
    by: str                       # the column that holds the employee id, the sign-in id or the id of a row of `parent`
    category: str | None = None   # None: `always` decides
    always: str = ""              # "delete" or "keep"
    reason: str = ""              # why it is kept, for always="keep"
    clear: dict = field(default_factory=dict)  # free text to clear when the row stays
    clear_unused: dict = field(default_factory=dict)  # also cleared, unless the row has one of the statuses in `needed`
    needed: tuple = ()
    still: str = ""               # text that stays and can name the person, in words for the reader
    entity_types: tuple = ()      # attachments only: what the file is attached to
    parent: type | None = None
    source: str | None = None     # its name in payroll source references
    exported: bool = True

    @property
    def by_subject(self) -> bool:
        return self.by != "employee_id" and self.by != "assignee_employee_id" and self.parent is None


WORK = "Shared work of the team. The name is no longer attached to it. Titles, texts, file names and links stay and can name the person."
# Order matters: a row is handled before the row it points at.
PARTS = (
    Part("Employee documents", EmployeeDocument, "employee_id", "documents", clear={"title": ERASED}, still="The link to the file stays and can contain the name."),
    Part("Exit cases", EmployeeExitCase, "employee_id", "employment", clear={"notes": None}),
    Part("Onboarding and exit tasks", OnboardingTask, "assignment_id", "employment", parent=OnboardingAssignment, still="A link to proof stays and can contain the name."),
    Part("Onboarding and exit checklists", OnboardingAssignment, "employee_id", "employment"),
    Part("Assets issued", EmployeeAsset, "employee_id", "employment"),
    Part("Employment history", EmploymentRecord, "employee_id", "employment", clear={"reason": None}),
    Part("Attendance corrections", AttendanceCorrection, "employee_id", "attendance", clear={"reason": ERASED, "review_reason": None}),
    Part("Attendance records", AttendanceRecord, "employee_id", "attendance", source="attendance"),
    Part("Shift assignments", RosterAssignment, "employee_id", "attendance"),
    Part("Leave requests", LeaveRequest, "employee_id", "attendance", clear={"reason": None, "review_note": None}, source="leave"),
    Part("Time entries", TimeEntry, "timesheet_id", "payroll", parent=Timesheet, clear={"description": ERASED}),
    Part("Timesheets", Timesheet, "employee_subject", "payroll", clear={"employee_reference": None, "review_reason": None}),
    Part("Pay records", CompensationRecord, "employee_id", "payroll", clear={"approval_note": None}),
    Part("Payroll lines", PayrollEntryLine, "entry_id", "payroll", parent=PayrollEntry),
    Part("Payroll entries", PayrollEntry, "employee_id", "payroll"),
    Part("Files attached to expense claims", Attachment, "entity_id", "finance", parent=ExpenseClaim, entity_types=("expense_claim",), clear={"file_name": ERASED},
         still="The link to the receipt stays as proof and can contain the name."),
    Part("Expense claims", ExpenseClaim, "employee_subject", "finance", clear={"review_reason": None}, clear_unused={"description": ERASED, "merchant": None}, needed=("Reimbursement Recorded",),
         still="The shop, description and references of a paid claim stay as proof and can name the person."),
    Part("Purchase request items", PurchaseRequestLine, "purchase_request_id", "finance", parent=PurchaseRequest, clear_unused={"description": ERASED}, needed=("Submitted", "Approved"),
         still="The items of a submitted or approved request stay as proof and can name the person."),
    Part("Purchase requests", PurchaseRequest, "requested_by", "finance", clear={"review_reason": None}, clear_unused={"title": ERASED, "purpose": ERASED}, needed=("Submitted", "Approved"),
         still="The title and purpose of a submitted or approved request stay as proof and can name the person."),
    Part("Login requests", AccessRequest, "employee_id", always="delete"),
    Part("Account adoption requests", IdentityAdoptionRequest, "employee_id", always="delete"),
    Part("Account update jobs", IdentitySyncJob, "subject", always="delete"),
    Part("Messages sent to the person", NotificationMessage, "recipient_subject", always="delete"),
    Part("Message preferences", NotificationPreference, "subject", always="delete"),
    Part("Project memberships", ProjectMember, "subject", always="delete"),
    Part("Assigned tasks", Task, "assignee_subject", always="keep", reason=WORK),
    Part("Task comments", TaskComment, "author_subject", always="keep", reason=WORK),
    Part("Files attached to tasks and projects", Attachment, "uploaded_by", always="keep", reason=WORK, entity_types=("task", "project")),
    Part("Assigned work orders", WorkOrder, "assignee_employee_id", always="keep", reason=WORK),
    Part("Privacy notice confirmations", PrivacyNoticeAcceptance, "subject", always="keep", reason="Proof that the notice was given. The name is no longer attached to it."),
    Part("Earlier privacy requests", PrivacyRequest, "employee_id", always="keep", reason="Proof of how each request was handled.", clear={"details": None, "answer": None}),
    Part("Legal holds", LegalHold, "employee_id", always="keep", reason="Proof that data was held back, and why.", exported=False),
    Part("Sign-in link", IdentitySubjectLink, "employee_id", always="delete"),
)
# Left out of an export: other people, and values that only mean something to the system.
HIDDEN = {"organization_id", "version", "idempotency_key", "invitation_id", "manager_employee_id", "reviewer_subject", "assigned_to", "outcome", "attempts", "max_attempts",
          "next_attempt_at", "last_error", "correlation_id"}
OUTSIDE = (
    "The sign-in account at the login provider. Remove it there.",
    "Files that a document, receipt or task points at. ASAA stores the link, not the file. A link that is kept can contain the person's name.",
    "Text of paid expense claims and of submitted or approved purchase requests: shop, title, description, purpose, items and references.",
    "Titles, texts, comments and file names of tasks, projects and work orders.",
    "The reason given for this erasure and the reasons of legal holds. Do not type the person's name there.",
    "Database backups, until they are replaced by newer ones.",
    "Register entries, notes and audit trail entries (reasons and file names) in which someone typed the person's name.",
)


def pseudonym(employee_id: str) -> str:
    return f"erased:{employee_id}"


def subjects_of(db: Session, employee: Employee) -> set[str]:
    """The sign-in ids of the person: linked now, used before, and the replacement after an erasure."""
    org = employee.organization_id
    earlier = set(db.scalars(select(AccessRequest.subject).where(AccessRequest.organization_id == org, AccessRequest.employee_id == employee.id, AccessRequest.subject.is_not(None))))
    others = set(db.scalars(select(IdentitySubjectLink.subject).where(IdentitySubjectLink.organization_id == org, IdentitySubjectLink.employee_id != employee.id)))
    linked = set(db.scalars(select(IdentitySubjectLink.subject).where(IdentitySubjectLink.organization_id == org, IdentitySubjectLink.employee_id == employee.id)))
    return (earlier - others) | linked | {pseudonym(employee.id)}


def rows_of(db: Session, employee: Employee, subjects: set[str], part: Part) -> list:
    if part.parent:
        parent = next(p for p in PARTS if p.model is part.parent)
        values = [row.id for row in rows_of(db, employee, subjects, parent)]
    else:
        values = sorted(subjects) if part.by_subject else [employee.id]
    if not values:
        return []
    query = select(part.model).where(getattr(part.model, part.by).in_(values))
    if part.model is not PurchaseRequestLine:  # has no organization of its own; its request was looked up with one
        query = query.where(part.model.organization_id == employee.organization_id)
    if part.entity_types:
        query = query.where(Attachment.entity_type.in_(part.entity_types))
    if part.model is IdentitySyncJob:
        query = query.where(IdentitySyncJob.status != "Pending")  # a waiting job may still have to close the account
    return list(db.scalars(query))


# ---- export ------------------------------------------------------------------------------------------------------------

def plain(value):
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    return str(value) if isinstance(value, Decimal) else value


def readable(row) -> dict:
    return {c.key: plain(getattr(row, c.key)) for c in row.__mapper__.column_attrs if c.key not in HIDDEN and not c.key.endswith("_by")}


def export(db: Session, employee: Employee) -> dict:
    subjects = subjects_of(db, employee)
    sections = [{"title": "Personal details", "records": [readable(employee)]}]
    for part in PARTS:
        rows = rows_of(db, employee, subjects, part) if part.exported else []
        if rows:
            sections.append({"title": part.label, "records": [readable(row) for row in rows]})
    return {"employee_id": employee.id, "sections": sections, "activity_log_entries": activity(db, employee.organization_id, subjects)}


def activity(db: Session, org: str, subjects: set[str]) -> int:
    return db.scalar(select(func.count(AuditEvent.id)).where(AuditEvent.organization_id == org, AuditEvent.actor_id.in_(subjects))) or 0


def mentions(db: Session, employee: Employee) -> list[dict]:
    """Register entries that contain the person's name, e-mail, code or sign-in id. They are free text, so a person has to judge them."""
    if employee.first_name == ERASED:
        return []
    names = [f"{employee.first_name} {employee.last_name}", employee.preferred_name and f"{employee.preferred_name} {employee.last_name}", employee.work_email, employee.employee_code]
    needles = {str(n).strip().lower() for n in names if n and len(str(n).strip()) > 2} | {s.lower() for s in subjects_of(db, employee)}
    found = []
    for row in db.scalars(select(GovernedRecord).where(GovernedRecord.organization_id == employee.organization_id).order_by(GovernedRecord.register_type, GovernedRecord.code)):
        text = " ".join([row.title, row.summary or "", row.owner_subject, *(str(v) for v in (row.data or {}).values())]).lower()
        if any(needle in text for needle in needles):
            found.append({"register": row.register_type, "code": row.code, "revision": row.revision})
    return found


# ---- erasure -----------------------------------------------------------------------------------------------------------

def add_months(day: date, months: int) -> date:
    year, month = divmod(day.year * 12 + day.month - 1 + months, 12)
    if year > 9999:
        return date.max
    return date(year, month + 1, min(day.day, calendar.monthrange(year, month + 1)[1]))


def left_on(db: Session, employee: Employee) -> date | None:
    org = employee.organization_id
    if employee.status == "Preboarding":  # never started
        return employee.created_at.date()
    return (db.scalar(select(func.max(EmploymentRecord.effective_from)).where(EmploymentRecord.organization_id == org, EmploymentRecord.employee_id == employee.id, EmploymentRecord.status == "Inactive"))
            or db.scalar(select(func.max(EmployeeExitCase.planned_last_day)).where(EmployeeExitCase.organization_id == org, EmployeeExitCase.employee_id == employee.id, EmployeeExitCase.status == "Completed")))


def active_hold(db: Session, employee: Employee) -> bool:
    return db.scalar(select(LegalHold.id).where(LegalHold.organization_id == employee.organization_id, LegalHold.employee_id == employee.id, LegalHold.released_at.is_(None)).limit(1)) is not None


def blockers(db: Session, employee: Employee) -> list[dict]:
    """Why this person's data cannot be erased now."""
    org, subjects, out = employee.organization_id, subjects_of(db, employee), []

    def exists(query) -> bool:
        return db.scalar(query.limit(1)) is not None
    if active_hold(db, employee):
        out.append({"code": "legal_hold", "message": "A legal hold is active for this person."})
    if employee.status not in {"Inactive", "Preboarding"}:
        out.append({"code": "still_employed", "message": "The person still works here. Complete the exit first."})
    if exists(select(AccessRequest.id).where(AccessRequest.organization_id == org, AccessRequest.employee_id == employee.id, AccessRequest.status.in_([*OPEN, ACTIVE, REMOVING]))) or (
            get_settings().identity_provider != "none"
            and exists(select(IdentitySyncJob.id).where(IdentitySyncJob.organization_id == org, IdentitySyncJob.subject.in_(subjects), IdentitySyncJob.status == "Pending"))):
        out.append({"code": "login_open", "message": "The person's login has not been closed yet."})
    if exists(select(ExpenseClaim.id).where(ExpenseClaim.organization_id == org, ExpenseClaim.employee_subject.in_(subjects), ExpenseClaim.status.in_(["Submitted", "Approved"]))):
        out.append({"code": "expenses_open", "message": "An expense claim is not settled yet."})
    if exists(select(PayrollEntry.id).join(PayrollRun, PayrollRun.id == PayrollEntry.run_id).where(PayrollEntry.organization_id == org, PayrollEntry.employee_id == employee.id, PayrollRun.status != "Closed")):
        out.append({"code": "payroll_open", "message": "A payroll run with this person is not closed yet."})
    return out


@dataclass
class Step:
    part: Part
    delete: list
    keep: list
    reason: str = ""
    keep_until: date | None = None
    used: list = field(default_factory=list)  # would be deleted, but a payroll entry refers to it
    date_only: bool = False  # the kept row is there for the day the person left; the rest of it is cleared


# What is cleared, on top of Part.clear, from a row that is only kept for the day the person left.
DATE_ONLY = {EmploymentRecord: {"department_id": None, "position_title": None, "manager_employee_id": None, "work_location": None},
             EmployeeExitCase: {"checklist_assignment_id": None, "reason_category": ERASED}}


def keep_leaving_date(steps: list[Step], employee: Employee, left: date | None) -> None:
    """Other records may still wait for their retention period, which counts from the day the person left. Keep the one row that holds that day."""
    waiting = any(step.keep for step in steps if step.part.category in CATEGORIES and step.part.category != "employment" and CATEGORIES[step.part.category][1])
    if not waiting or left is None or employee.status == "Preboarding":  # somebody who never started is counted from the day the record was made
        return
    for model, day, status in ((EmploymentRecord, "effective_from", "Inactive"), (EmployeeExitCase, "planned_last_day", "Completed")):  # the order of left_on()
        for step in steps:
            row = next((r for r in step.delete if step.part.model is model and r.status == status and getattr(r, day) == left), None)
            if row:
                step.delete.remove(row)
                step.keep, step.date_only = [row], True
                step.reason = "Only the day the person left is kept. It decides when the other records can be deleted."
                return


def plan(db: Session, employee: Employee) -> list[Step]:
    org, subjects = employee.organization_id, subjects_of(db, employee)
    periods = {row.category: row for row in db.scalars(select(RetentionPeriod).where(RetentionPeriod.organization_id == org))}
    left, now = left_on(db, employee), business_today(db, org)
    in_payroll = {(ref["type"], ref["id"]) for refs in db.scalars(select(PayrollEntry.source_references).where(PayrollEntry.organization_id == org, PayrollEntry.employee_id == employee.id)) for ref in refs or []}
    steps = []
    for part in PARTS:
        rows = rows_of(db, employee, subjects, part)
        if not rows:
            continue
        if part.category is None:
            steps.append(Step(part, rows, []) if part.always == "delete" else Step(part, [], rows, part.reason))
            continue
        period, deletable = periods.get(part.category), CATEGORIES[part.category][1]
        until = add_months(left, period.keep_months) if left and period and period.keep_months is not None else None
        basis = f" Reason given by the organization: {period.basis}" if period and period.basis else ""
        if not deletable:
            step = Step(part, [], rows, "Payments, totals and the audit trail depend on this record, so it is not deleted." + basis, until)
        elif period is None or period.keep_months is None:
            step = Step(part, [], rows, "The organization has not set a retention period for this kind of record, so nothing is deleted.")
        elif until is None:
            step = Step(part, [], rows, "The day the person left is not recorded, so the retention period cannot be worked out." + basis)
        elif until > now:
            step = Step(part, [], rows, "The organization's retention period has not passed yet." + basis, until)
        else:
            used = [row for row in rows if part.source and (part.source, row.id) in in_payroll]
            step = Step(part, [row for row in rows if row not in used], [], used=used)
        steps.append(step)
    keep_leaving_date(steps, employee, left)
    return steps


def describe(db: Session, employee: Employee, steps: list[Step]) -> list[dict]:
    """The plan in words: one line per kind of record and action."""
    subjects = subjects_of(db, employee)
    lines = [{"label": "Name, e-mail, phone and employee code", "records": 1, "action": "erased", "reason": None, "keep_until": None}]
    for step in steps:
        for action, rows, reason in (("deleted", step.delete, None), ("kept", step.keep, step.reason), ("kept", step.used, "A payroll entry refers to this record, so it is not deleted.")):
            if rows:
                if action == "kept" and step.part.still:
                    reason = f"{reason} {step.part.still}"
                lines.append({"label": step.part.label, "records": len(rows), "action": action, "reason": reason, "keep_until": step.keep_until.isoformat() if step.keep_until and action == "kept" else None})
    for label, records, reason in (
            ("Company records that show the sign-in id as author, owner or approver", authored(db, employee.organization_id, subjects, steps), "Evidence of who decided what. ASAA no longer links the id to a name."),
            ("Audit trail entries made by the person", activity(db, employee.organization_id, subjects), "The audit trail cannot be changed. It holds the sign-in id. A reason that someone typed may still name the person.")):
        if records:
            lines.append({"label": label, "records": records, "action": "kept", "reason": reason, "keep_until": None})
    return lines


def authored(db: Session, org: str, subjects: set[str], steps: list[Step]) -> int:
    """Rows that name the sign-in id but do not belong to the person, for example a leave request of somebody else that they approved."""
    own: dict[str, list[str]] = {}
    for step in steps:
        own.setdefault(step.part.model.__tablename__, []).extend(row.id for row in [*step.delete, *step.keep, *step.used])
    total = 0
    for table in Base.metadata.tables.values():
        columns = [c for c in table.columns if isinstance(c.type, String) and (c.name.endswith(("_by", "subject")) or c.name == "assigned_to")]
        if table.name == AuditEvent.__tablename__ or not columns or "organization_id" not in table.columns:
            continue
        query = select(func.count()).select_from(table).where(table.c.organization_id == org, or_(*(c.in_(subjects) for c in columns)))
        if own.get(table.name):
            query = query.where(table.c.id.not_in(own[table.name]))
        total += db.scalar(query) or 0
    return total


def row_needed(part: Part, row) -> bool:
    return not part.needed or (row.purchase_request if part.model is PurchaseRequestLine else row).status in part.needed


def erase(db: Session, employee: Employee) -> list[dict]:
    """Carry the plan out in the caller's transaction and return what was done."""
    steps = plan(db, employee)
    done = describe(db, employee, steps)
    subjects, replacement, confirmed = subjects_of(db, employee), pseudonym(employee.id), set()
    for step in steps:
        for row in step.delete:
            db.delete(row)
        for row in [*step.keep, *step.used]:
            if step.part.model is PrivacyNoticeAcceptance:  # someone with two sign-in ids may have confirmed the same notice twice
                if row.notice_id in confirmed:
                    db.delete(row)
                    continue
                confirmed.add(row.notice_id)
            for column in row.__mapper__.column_attrs:
                if isinstance(column.columns[0].type, String) and getattr(row, column.key) in subjects:
                    setattr(row, column.key, replacement)
            extra = DATE_ONLY[step.part.model] if step.date_only else {} if row_needed(step.part, row) else step.part.clear_unused
            for name, value in {**step.part.clear, **extra}.items():
                if getattr(row, name) is not None:
                    setattr(row, name, value)
        db.flush()  # keeps the order of PARTS
    employee.first_name, employee.last_name = ERASED, f"person {employee.id[:8]}"
    employee.preferred_name = employee.work_email = employee.work_phone = employee.employee_code = employee.time_zone = None
    db.flush()  # the status stays: for somebody who never started it tells left_on() which day counts
    return done
