"""Privacy notice, personal-data requests, erasure with a second person's approval, legal holds and retention periods.

  * Notice: HR edits the draft; only the owner publishes it. Everybody signed in sees the published version and confirms having read it. A new version
    asks again. The confirmation is a record that the notice was given, not consent to anything.
  * Requests: a person asks for a copy, a correction or erasure of their own data under "My work"; HR can also start one. Nobody answers their own
    request or makes their own copy.
  * Erasure: one person sends it for approval, another one with privacy:erasure:approve decides. Neither may be the person concerned. It is refused
    while a legal hold is active or something is unfinished (person_data.blockers).
  * Audit entries never contain names, reasons or notes."""
from datetime import datetime, timezone
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from sqlalchemy.orm.exc import StaleDataError

from asaa_ap.database import get_db
from asaa_ap.models import AuditEvent
from asaa_ap.security import Principal, get_principal, require_permission
from asaa_identity.models import IdentitySubjectLink
from asaa_people.models import Employee, EmployeeDocument
from asaa_people.self_service import own_employee
from asaa_privacy import person_data
from asaa_privacy.models import LegalHold, PrivacyNotice, PrivacyNoticeAcceptance, PrivacyRequest, RetentionPeriod
from asaa_privacy.starter_notice import FILL_IN, STARTER_BODY, STARTER_TITLE

router = APIRouter(prefix="/api/v1/privacy", tags=["Data Protection"])
Db = Annotated[Session, Depends(get_db)]
Corr = Annotated[str | None, Header()]
SignedIn = Annotated[Principal, Depends(get_principal)]
Reader = Annotated[Principal, Depends(require_permission("privacy:request:read"))]
Handler = Annotated[Principal, Depends(require_permission("privacy:request:write"))]
Kind = Literal["access", "correction", "erasure"]
OPEN, PENDING, COMPLETED, DECLINED, REJECTED = "Open", "Pending Approval", "Completed", "Declined", "Rejected"

CHANGED_WHILE_ERASING = "A record of this person changed at the same moment. Nothing was erased; try again."


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class NoticeAccept(Strict):
    notice_id: str = Field(min_length=1, max_length=36)


class NoticeDraft(Strict):
    title: str = Field(min_length=3, max_length=200)
    body: str = Field(min_length=20, max_length=40_000)
    expected_version: int | None = Field(default=None, ge=1)  # of the draft that was edited; empty when there was none


class NoticePublish(Strict):
    expected_version: int = Field(ge=1)
    reviewed: Literal[True]


class RetentionWrite(Strict):
    keep_months: int | None = Field(default=None, ge=0, le=1200)
    basis: str | None = Field(default=None, max_length=500)


class OwnRequestCreate(Strict):
    kind: Kind
    details: str | None = Field(default=None, max_length=2000)


class RequestCreate(OwnRequestCreate):
    employee_id: str = Field(min_length=1, max_length=36)


class RequestClose(Strict):
    done: bool
    answer: str = Field(min_length=3, max_length=1000)


class ErasureReview(Strict):
    decision: Literal["approve", "reject"]
    reason: str = Field(min_length=3, max_length=1000)


class HoldReason(Strict):
    reason: str = Field(min_length=3, max_length=1000)


def audit(db: Session, principal: Principal, action: str, entity_type: str, entity_id: str, correlation_id: str | None, **details) -> None:
    db.add(AuditEvent(organization_id=principal.organization_id, actor_id=principal.subject, action=action, entity_type=entity_type, entity_id=entity_id,
                      details=details, correlation_id=correlation_id))


def conflict(code: str, message: str, **extra) -> HTTPException:
    return HTTPException(status_code=409, detail={"code": code, "message": message, **extra})


def save(db: Session, code: str, message: str) -> None:
    """Commit; a simultaneous change by somebody else is reported instead of overwritten."""
    try:
        db.commit()
    except (IntegrityError, StaleDataError):
        db.rollback()
        raise conflict(code, message) from None


def now() -> datetime:
    return datetime.now(timezone.utc)


# ---- notice ------------------------------------------------------------------------------------------------------------

def dump_notice(row: PrivacyNotice) -> dict:
    return {"id": row.id, "number": row.number, "title": row.title, "body": row.body, "status": row.status, "published_at": row.published_at, "updated_at": row.updated_at, "version": row.version}


def notice_with(db: Session, org: str, status: str) -> PrivacyNotice | None:
    return db.scalar(select(PrivacyNotice).where(PrivacyNotice.organization_id == org, PrivacyNotice.status == status).order_by(PrivacyNotice.number.desc()).limit(1))


@router.get("/notice")
def current_notice(db: Db, principal: SignedIn):
    """The published notice and whether the caller has confirmed this version."""
    row = notice_with(db, principal.organization_id, "Published")
    if not row:
        return {"notice": None, "accepted_at": None}
    accepted = db.scalar(select(PrivacyNoticeAcceptance.accepted_at).where(PrivacyNoticeAcceptance.organization_id == row.organization_id,
                                                                           PrivacyNoticeAcceptance.notice_id == row.id, PrivacyNoticeAcceptance.subject == principal.subject))
    return {"notice": {"id": row.id, "number": row.number, "title": row.title, "body": row.body, "published_at": row.published_at}, "accepted_at": accepted}


@router.post("/notice/accept")
def accept_notice(payload: NoticeAccept, db: Db, principal: SignedIn, x_correlation_id: Corr = None):
    row = notice_with(db, principal.organization_id, "Published")
    if not row or row.id != payload.notice_id:
        raise conflict("notice_changed", "The privacy notice has changed. Read the new version first.")
    mine = select(PrivacyNoticeAcceptance).where(PrivacyNoticeAcceptance.organization_id == row.organization_id, PrivacyNoticeAcceptance.notice_id == row.id,
                                                 PrivacyNoticeAcceptance.subject == principal.subject)
    accepted = db.scalar(mine)
    if not accepted:
        accepted = PrivacyNoticeAcceptance(organization_id=row.organization_id, notice_id=row.id, notice_number=row.number, subject=principal.subject)
        db.add(accepted)
        audit(db, principal, "privacy.notice_accepted", "privacy_notice", row.id, x_correlation_id, number=row.number)
        try:
            db.commit()
        except IntegrityError:  # confirmed in another window at the same moment
            db.rollback()
            accepted = db.scalar(mine)
    return {"notice_id": payload.notice_id, "accepted_at": accepted.accepted_at}


@router.get("/notices")
def list_notices(db: Db, principal: Annotated[Principal, Depends(require_permission("privacy:notice:write"))]):
    org = principal.organization_id
    rows = db.scalars(select(PrivacyNotice).where(PrivacyNotice.organization_id == org).order_by(PrivacyNotice.number.desc())).all()
    counts = dict(db.execute(select(PrivacyNoticeAcceptance.notice_id, func.count()).where(PrivacyNoticeAcceptance.organization_id == org).group_by(PrivacyNoticeAcceptance.notice_id)).all())
    return {"notices": [{**dump_notice(row), "confirmed_by": counts.get(row.id, 0)} for row in rows], "starter": {"title": STARTER_TITLE, "body": STARTER_BODY}, "fill_in": FILL_IN}


@router.put("/notices/draft")
def save_draft(payload: NoticeDraft, db: Db, principal: Annotated[Principal, Depends(require_permission("privacy:notice:write"))], x_correlation_id: Corr = None):
    org, changed = principal.organization_id, "Somebody else changed the draft. Refresh the page and try again."
    row = notice_with(db, org, "Draft")
    if (row.version if row else None) != payload.expected_version:
        raise conflict("draft_changed", changed)
    if row:
        row.title, row.body, row.updated_by = payload.title, payload.body, principal.subject
    else:
        number = (db.scalar(select(func.max(PrivacyNotice.number)).where(PrivacyNotice.organization_id == org)) or 0) + 1
        row = PrivacyNotice(organization_id=org, number=number, title=payload.title, body=payload.body, status="Draft", updated_by=principal.subject)
        db.add(row)
    try:
        db.flush()
    except (IntegrityError, StaleDataError):
        db.rollback()
        raise conflict("draft_changed", changed) from None
    audit(db, principal, "privacy.notice_draft_saved", "privacy_notice", row.id, x_correlation_id, number=row.number)
    save(db, "draft_changed", changed)
    return dump_notice(row)


@router.post("/notices/{notice_id}/publish")
def publish_notice(notice_id: str, payload: NoticePublish, db: Db, principal: Annotated[Principal, Depends(require_permission("privacy:notice:publish"))], x_correlation_id: Corr = None):
    """The owner confirms the text. From now on everybody is asked to read this version."""
    org = principal.organization_id
    row = db.scalar(select(PrivacyNotice).where(PrivacyNotice.id == notice_id, PrivacyNotice.organization_id == org).with_for_update())
    if not row:
        raise HTTPException(status_code=404, detail="Privacy notice not found")
    if row.status != "Draft" or row.version != payload.expected_version:
        raise conflict("draft_changed", "The draft has changed since you opened it. Refresh the page and read it again.")
    if FILL_IN.lower() in f"{row.title} {row.body}".lower():
        raise conflict("notice_incomplete", f"The text still has parts marked {FILL_IN} …]. Complete them first.")
    for old in db.scalars(select(PrivacyNotice).where(PrivacyNotice.organization_id == org, PrivacyNotice.status == "Published").with_for_update()):
        old.status = "Superseded"
    row.status, row.published_at, row.published_by = "Published", now(), principal.subject
    audit(db, principal, "privacy.notice_published", "privacy_notice", row.id, x_correlation_id, number=row.number)
    save(db, "draft_changed", "Somebody else changed the notice at the same moment. Refresh the page.")
    return dump_notice(row)


# ---- retention periods -------------------------------------------------------------------------------------------------

@router.get("/retention")
def list_retention(db: Db, principal: Reader):
    rows = {row.category: row for row in db.scalars(select(RetentionPeriod).where(RetentionPeriod.organization_id == principal.organization_id))}
    return [{"category": key, "label": label, "deletable": deletable, "keep_months": rows[key].keep_months if key in rows else None, "basis": rows[key].basis if key in rows else None}
            for key, (label, deletable) in person_data.CATEGORIES.items()]


@router.put("/retention/{category}")
def set_retention(category: str, payload: RetentionWrite, db: Db, principal: Annotated[Principal, Depends(require_permission("privacy:retention:write"))], x_correlation_id: Corr = None):
    if category not in person_data.CATEGORIES:
        raise HTTPException(status_code=404, detail="Unknown kind of record")
    row = db.get(RetentionPeriod, (principal.organization_id, category))
    before = row.keep_months if row else None
    if not row:
        row = RetentionPeriod(organization_id=principal.organization_id, category=category)
        db.add(row)
    row.keep_months, row.basis, row.updated_by = payload.keep_months, payload.basis or None, principal.subject
    audit(db, principal, "privacy.retention_changed", "privacy_retention_period", category, x_correlation_id, before=before, after=payload.keep_months)
    save(db, "retention_changed", "Somebody else changed this at the same moment. Refresh the page.")
    return {"category": category, "keep_months": row.keep_months, "basis": row.basis}


# ---- requests ----------------------------------------------------------------------------------------------------------

def name_of(employee: Employee) -> str:
    return f"{employee.first_name} {employee.last_name}"


def dump_request(row: PrivacyRequest, employee: Employee | None = None) -> dict:
    out = {"id": row.id, "kind": row.kind, "status": row.status, "details": row.details, "created_at": row.created_at, "decided_at": row.decided_at, "answer": row.answer}
    return {**out, "employee_id": row.employee_id, "employee_name": name_of(employee), "created_by": row.created_by, "submitted_by": row.submitted_by, "decided_by": row.decided_by,
            "outcome": row.outcome} if employee else out


def employee_for(db: Session, principal: Principal, employee_id: str, lock: bool = False) -> Employee:
    query = select(Employee).where(Employee.id == employee_id, Employee.organization_id == principal.organization_id)
    row = db.scalar(query.with_for_update() if lock else query)
    if not row:
        raise HTTPException(status_code=404, detail="Employee not found")
    return row


def request_for(db: Session, principal: Principal, request_id: str) -> tuple[PrivacyRequest, Employee]:
    """The employee row is locked: a legal hold and an approval for the same person can never pass each other."""
    row = db.scalar(select(PrivacyRequest).where(PrivacyRequest.id == request_id, PrivacyRequest.organization_id == principal.organization_id))
    if not row:
        raise HTTPException(status_code=404, detail="Request not found")
    employee = employee_for(db, principal, row.employee_id, lock=True)
    db.refresh(row)
    return row, employee


def refuse_own(db: Session, principal: Principal, employee_id: str) -> None:
    if db.scalar(select(IdentitySubjectLink.id).where(IdentitySubjectLink.organization_id == principal.organization_id, IdentitySubjectLink.employee_id == employee_id,
                                                      IdentitySubjectLink.subject == principal.subject)):
        raise HTTPException(status_code=403, detail={"code": "own_data", "message": "Someone else has to decide about your own data."})


def refuse_blocked(db: Session, employee: Employee) -> None:
    found = person_data.blockers(db, employee)
    if found:
        raise conflict("erasure_blocked", "This cannot be erased now. " + " ".join(item["message"] for item in found), blockers=[item["code"] for item in found])


def add_request(db: Session, principal: Principal, employee: Employee, payload: OwnRequestCreate, status: str, correlation_id: str | None) -> PrivacyRequest:
    if db.scalar(select(PrivacyRequest.id).where(PrivacyRequest.organization_id == employee.organization_id, PrivacyRequest.employee_id == employee.id,
                                                 PrivacyRequest.kind == payload.kind, PrivacyRequest.status.in_([OPEN, PENDING])).limit(1)):
        raise conflict("request_open", "There is already an open request of this kind for this person.")
    row = PrivacyRequest(organization_id=employee.organization_id, employee_id=employee.id, kind=payload.kind, details=payload.details or None, status=status,
                         created_by=principal.subject, submitted_by=principal.subject if status == PENDING else None)
    db.add(row)
    db.flush()
    audit(db, principal, "privacy.request_created", "privacy_request", row.id, correlation_id, kind=row.kind, status=row.status, employee_id=employee.id)
    db.commit()
    return row


@router.get("/my/requests")
def my_requests(db: Db, principal: Annotated[Principal, Depends(require_permission("hr:self:read"))]):
    employee = own_employee(db, principal)
    return [dump_request(row) for row in db.scalars(select(PrivacyRequest).where(PrivacyRequest.organization_id == principal.organization_id, PrivacyRequest.employee_id == employee.id)
                                                    .order_by(PrivacyRequest.created_at.desc()))]


@router.post("/my/requests", status_code=201)
def ask_about_my_data(payload: OwnRequestCreate, db: Db, principal: Annotated[Principal, Depends(require_permission("hr:self:read"))], x_correlation_id: Corr = None):
    # Audited in add_request().
    employee = employee_for(db, principal, own_employee(db, principal).id, lock=True)
    return dump_request(add_request(db, principal, employee, payload, OPEN, x_correlation_id))


@router.get("/requests")
def list_requests(db: Db, principal: Reader, limit: int = Query(default=200, ge=1, le=500)):
    rows = db.execute(select(PrivacyRequest, Employee).join(Employee, Employee.id == PrivacyRequest.employee_id).where(
        PrivacyRequest.organization_id == principal.organization_id, Employee.organization_id == principal.organization_id).order_by(PrivacyRequest.created_at.desc()).limit(limit)).all()
    return [dump_request(row, employee) for row, employee in rows]


@router.post("/requests", status_code=201)
def start_request(payload: RequestCreate, db: Db, principal: Handler, x_correlation_id: Corr = None):
    """HR records a request. An erasure goes straight to the second person. Audited in add_request()."""
    employee = employee_for(db, principal, payload.employee_id, lock=True)
    erasure = payload.kind == "erasure"
    if erasure:
        refuse_own(db, principal, employee.id)
        refuse_blocked(db, employee)
    return dump_request(add_request(db, principal, employee, payload, PENDING if erasure else OPEN, x_correlation_id), employee)


@router.post("/requests/{request_id}/submit")
def submit_erasure(request_id: str, db: Db, principal: Handler, x_correlation_id: Corr = None):
    """Send an erasure that the person asked for to the second person."""
    row, employee = request_for(db, principal, request_id)
    if row.kind != "erasure" or row.status != OPEN:
        raise conflict("not_open", "Only an open erasure request can be sent for approval.")
    refuse_own(db, principal, employee.id)
    refuse_blocked(db, employee)
    row.status, row.submitted_by = PENDING, principal.subject
    audit(db, principal, "privacy.erasure_submitted", "privacy_request", row.id, x_correlation_id, employee_id=employee.id)
    save(db, "request_changed", "The request has changed. Refresh the page.")
    return dump_request(row, employee)


@router.post("/requests/{request_id}/close")
def close_request(request_id: str, payload: RequestClose, db: Db, principal: Handler, x_correlation_id: Corr = None):
    """Answer a copy or correction request, or decline any request. An erasure is only completed by its approval."""
    row, employee = request_for(db, principal, request_id)
    refuse_own(db, principal, employee.id)
    if row.status not in {OPEN, PENDING}:
        raise conflict("not_open", "This request has been closed already.")
    if row.kind == "erasure" and payload.done:
        raise conflict("needs_approval", "An erasure has to be approved by a second person.")
    row.status, row.answer, row.decided_by, row.decided_at = COMPLETED if payload.done else DECLINED, payload.answer, principal.subject, now()
    audit(db, principal, "privacy.request_closed", "privacy_request", row.id, x_correlation_id, kind=row.kind, status=row.status, employee_id=employee.id)
    save(db, "request_changed", "The request has changed. Refresh the page.")
    return dump_request(row, employee)


@router.post("/requests/{request_id}/review")
def review_erasure(request_id: str, payload: ErasureReview, db: Db, principal: Annotated[Principal, Depends(require_permission("privacy:erasure:approve"))], x_correlation_id: Corr = None):
    """The second person's decision. Approving erases at once, in the same transaction; it cannot be undone."""
    row, employee = request_for(db, principal, request_id)
    if row.kind != "erasure" or row.status != PENDING:
        raise conflict("not_waiting_for_approval", "This request is not waiting for approval.")
    refuse_own(db, principal, employee.id)
    if principal.subject in {row.created_by, row.submitted_by}:
        raise HTTPException(status_code=403, detail={"code": "second_person_needed", "message": "Someone other than the person who sent this request has to approve it."})
    outcome = None
    if payload.decision == "approve":
        refuse_blocked(db, employee)
        try:
            outcome = person_data.erase(db, employee)
        except StaleDataError:
            db.rollback()
            raise conflict("request_changed", CHANGED_WHILE_ERASING) from None
    row.status, row.answer, row.decided_by, row.decided_at, row.outcome = COMPLETED if outcome else REJECTED, payload.reason, principal.subject, now(), outcome
    audit(db, principal, "privacy.erasure_reviewed", "privacy_request", row.id, x_correlation_id, employee_id=employee.id, decision=payload.decision,
          **({action: sum(item["records"] for item in outcome if item["action"] == action) for action in ("deleted", "kept")} if outcome else {}))
    save(db, "request_changed", CHANGED_WHILE_ERASING)
    return dump_request(row, employee)


# ---- one person's data -------------------------------------------------------------------------------------------------

@router.get("/people/{employee_id}")
def erasure_preview(employee_id: str, db: Db, principal: Reader):
    """What an erasure would do today. Nothing is changed."""
    employee = employee_for(db, principal, employee_id)
    steps = person_data.plan(db, employee)
    files = [row.storage_reference for step in steps if step.part.model is EmployeeDocument for row in step.delete]
    return {"employee_id": employee.id, "employee_name": name_of(employee), "blockers": person_data.blockers(db, employee), "plan": person_data.describe(db, employee, steps),
            "files": files, "mentions": person_data.mentions(db, employee), "outside": person_data.OUTSIDE}


@router.post("/people/{employee_id}/export")
def export_person(employee_id: str, db: Db, principal: Annotated[Principal, Depends(require_permission("privacy:export"))], x_correlation_id: Corr = None):
    """A copy of everything ASAA holds about one person, to be checked by HR before it is handed over.
    Nobody makes their own: notes in it can be about other people, so somebody else has to check it first. They ask for it under "My work"."""
    employee = employee_for(db, principal, employee_id)
    refuse_own(db, principal, employee.id)
    data = person_data.export(db, employee)
    audit(db, principal, "privacy.person_exported", "hr_employee", employee.id, x_correlation_id, records=sum(len(section["records"]) for section in data["sections"]))
    db.commit()
    return {"data": {**data, "created_at": now()}, "mentions": person_data.mentions(db, employee)}


# ---- legal holds -------------------------------------------------------------------------------------------------------

def dump_hold(row: LegalHold, employee: Employee) -> dict:
    return {"id": row.id, "employee_id": employee.id, "employee_name": name_of(employee), "reason": row.reason, "placed_at": row.placed_at, "placed_by": row.placed_by,
            "active": row.released_at is None, "released_at": row.released_at, "released_by": row.released_by, "release_reason": row.release_reason}


@router.get("/holds")
def list_holds(db: Db, principal: Reader):
    rows = db.execute(select(LegalHold, Employee).join(Employee, Employee.id == LegalHold.employee_id).where(
        LegalHold.organization_id == principal.organization_id, Employee.organization_id == principal.organization_id).order_by(LegalHold.placed_at.desc())).all()
    return [dump_hold(row, employee) for row, employee in rows]


@router.post("/people/{employee_id}/holds", status_code=201)
def place_hold(employee_id: str, payload: HoldReason, db: Db, principal: Annotated[Principal, Depends(require_permission("privacy:hold:write"))], x_correlation_id: Corr = None):
    employee = employee_for(db, principal, employee_id, lock=True)
    row = LegalHold(organization_id=principal.organization_id, employee_id=employee.id, reason=payload.reason, placed_by=principal.subject)
    db.add(row)
    db.flush()
    audit(db, principal, "privacy.hold_placed", "privacy_legal_hold", row.id, x_correlation_id, employee_id=employee.id)
    db.commit()
    return dump_hold(row, employee)


@router.post("/holds/{hold_id}/release")
def release_hold(hold_id: str, payload: HoldReason, db: Db, principal: Annotated[Principal, Depends(require_permission("privacy:hold:release"))], x_correlation_id: Corr = None):
    row = db.scalar(select(LegalHold).where(LegalHold.id == hold_id, LegalHold.organization_id == principal.organization_id).with_for_update())
    if not row:
        raise HTTPException(status_code=404, detail="Legal hold not found")
    if row.released_at:
        raise conflict("hold_released", "This hold has been released already.")
    refuse_own(db, principal, row.employee_id)
    row.released_at, row.released_by, row.release_reason = now(), principal.subject, payload.reason
    audit(db, principal, "privacy.hold_released", "privacy_legal_hold", row.id, x_correlation_id, employee_id=row.employee_id)
    db.commit()
    return dump_hold(row, employee_for(db, principal, row.employee_id))
