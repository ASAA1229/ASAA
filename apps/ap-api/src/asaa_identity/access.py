"""Sign-in access for employees: request -> approval -> invitation -> active, and removal.

  * HR asks for a role for an employee. The basic Employee role needs no further approval; every other role waits for a holder of identity:access:approve
    (the owner). A holder who asks themselves has approved it by asking. Nobody can ask for, or approve, access for their own record.
  * process() does the provider part: it sends the invitation, notices when it was accepted, links the account to the employee record (so leave,
    attendance and offboarding know who it is) and sets the role. It runs in the background and only when Auth0 is connected; until then approved
    requests wait.
  * An address that already belongs to a member is not invited again. If that would change the role someone holds, a basic request that nobody approved
    goes to the owner first, and an account holding a role ASAA does not give out (the owner) is never touched."""
import logging
from datetime import datetime, timedelta, timezone
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from asaa_ap.config import get_settings
from asaa_ap.database import get_db
from asaa_ap.models import AuditEvent
from asaa_ap.observability import redact
from asaa_ap.security import Principal, require_permission
from asaa_identity.access_roles import ACCESS_ROLES, BY_PROVIDER_ROLE
from asaa_identity.email_domain import active_domain, on_domain
from asaa_identity.models import AccessRequest, IdentitySubjectLink
from asaa_identity.provider import PermanentProviderError, ProviderError, TransientProviderError
from asaa_identity.runner import wake
from asaa_people.models import Employee

log = logging.getLogger("asaa.identity.access")
router = APIRouter(prefix="/api/v1/access", tags=["Sign-in Access"])
Db = Annotated[Session, Depends(get_db)]
Corr = Annotated[str | None, Header()]
SYSTEM_ACTOR = "system:access"
PENDING, APPROVED, INVITED, ACTIVE, REMOVING = "Pending Approval", "Approved", "Invited", "Active", "Removing"
OPEN = (PENDING, APPROVED, INVITED)
GONE = {"Inactive", "Suspended"}  # someone serving notice still works, so they keep their access until the exit is completed
MAX_ATTEMPTS = 8


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def automation_on() -> bool:
    return get_settings().identity_provider == "auth0"


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class AccessRequestIn(Strict):
    employee_id: str = Field(min_length=1, max_length=36)
    role_key: str = Field(min_length=1, max_length=40)
    email: str | None = Field(default=None, max_length=320)


class AccessReviewIn(Strict):
    decision: Literal["approve", "reject"]
    reason: str | None = Field(default=None, max_length=500)


def record(db: Session, row: AccessRequest, actor: str, action: str, correlation_id: str | None = None, **details) -> None:
    """Audit entry. The address is personal data and stays out of it."""
    db.add(AuditEvent(organization_id=row.organization_id, actor_id=actor, action=action, entity_type="identity_access_request", entity_id=row.id,
                      details={"employee_id": row.employee_id, "role": row.role_key, "status": row.status, **details}, correlation_id=correlation_id))


def dump(row: AccessRequest, employee: Employee | None = None) -> dict:
    return {"id": row.id, "employee_id": row.employee_id, "employee_name": f"{employee.first_name} {employee.last_name}" if employee else None, "email": row.email,
            "role_key": row.role_key, "role_label": ACCESS_ROLES[row.role_key].label if row.role_key in ACCESS_ROLES else row.role_key, "status": row.status, "note": row.note,
            "requested_at": row.requested_at, "requested_by": row.requested_by, "reviewed_at": row.reviewed_at, "review_reason": row.review_reason,
            "invitation_expires_at": row.invitation_expires_at if row.status == INVITED else None}


def request_or_404(db: Session, principal: Principal, request_id: str) -> AccessRequest:
    row = db.scalar(select(AccessRequest).where(AccessRequest.id == request_id, AccessRequest.organization_id == principal.organization_id).with_for_update())
    if not row:
        raise HTTPException(status_code=404, detail="Access request not found")
    return row


def employee_of(db: Session, row: AccessRequest) -> Employee:
    return db.scalar(select(Employee).where(Employee.id == row.employee_id, Employee.organization_id == row.organization_id))


def refuse_own_record(db: Session, principal: Principal, employee_id: str) -> None:
    link = db.scalar(select(IdentitySubjectLink.id).where(IdentitySubjectLink.organization_id == principal.organization_id,
                                                          IdentitySubjectLink.employee_id == employee_id, IdentitySubjectLink.subject == principal.subject))
    if link:
        raise HTTPException(status_code=403, detail={"code": "own_access", "message": "Someone else has to decide about your own access."})


def conflict(code: str, message: str) -> HTTPException:
    return HTTPException(status_code=409, detail={"code": code, "message": message})


@router.get("/roles")
def list_access_roles(principal: Annotated[Principal, Depends(require_permission("identity:access:read"))]):
    return {"automation": automation_on(), "roles": [{"key": r.key, "label": r.label, "description": r.description, "needs_approval": r.elevated} for r in ACCESS_ROLES.values()]}


@router.get("/requests")
def list_access_requests(db: Db, principal: Annotated[Principal, Depends(require_permission("identity:access:read"))], limit: int = Query(default=200, ge=1, le=500)):
    rows = db.execute(select(AccessRequest, Employee).join(Employee, Employee.id == AccessRequest.employee_id).where(
        AccessRequest.organization_id == principal.organization_id, Employee.organization_id == principal.organization_id).order_by(AccessRequest.requested_at.desc()).limit(limit)).all()
    if any(row.status == INVITED for row, _ in rows):
        wake()  # look whether an invitation was accepted; the result shows on the next refresh
    return [dump(row, employee) for row, employee in rows]


@router.post("/requests", status_code=201)
def request_access(payload: AccessRequestIn, db: Db, principal: Annotated[Principal, Depends(require_permission("identity:access:request"))], x_correlation_id: Corr = None):
    org = principal.organization_id
    role = ACCESS_ROLES.get(payload.role_key)
    if not role:
        raise HTTPException(status_code=422, detail={"code": "unknown_role", "message": "Choose one of the listed roles."})
    # The employee row is locked so that two requests at the same moment cannot both pass the check for an open one.
    employee = db.scalar(select(Employee).where(Employee.id == payload.employee_id, Employee.organization_id == org).with_for_update())
    if not employee:
        raise HTTPException(status_code=404, detail="Employee not found")
    if employee.status in GONE:
        raise conflict("employee_not_active", "This person is not an active employee.")
    refuse_own_record(db, principal, employee.id)
    email = (payload.email or employee.work_email or "").strip().lower()
    name, at, host = email.partition("@")
    if not (name and at and "." in host and "@" not in host) or any(c.isspace() for c in email):
        raise HTTPException(status_code=422, detail={"code": "email_needed", "message": "Enter the e-mail address the person signs in with."})
    domain = active_domain(db, org)
    if domain and not on_domain(email, domain.domain):
        raise HTTPException(status_code=422, detail={"code": "email_not_on_company_domain", "message": f"Access is only given to addresses that end with @{domain.domain}."})
    rows = db.scalars(select(AccessRequest).where(AccessRequest.organization_id == org, AccessRequest.employee_id == employee.id)).all()
    if any(r.status in OPEN for r in rows):
        raise conflict("access_request_open", "There is already an open request for this person. Withdraw it first.")
    if any(r.status == REMOVING for r in rows):
        raise conflict("access_being_removed", "Access is being removed. Try again in a minute.")
    if any(r.status == ACTIVE and r.role_key == role.key for r in rows):
        raise conflict("access_already_active", f"This person already has the role {role.label}.")
    other = db.scalar(select(AccessRequest.id).where(AccessRequest.organization_id == org, func.lower(AccessRequest.email) == email, AccessRequest.employee_id != employee.id,
                                                     AccessRequest.status.in_([*OPEN, ACTIVE, REMOVING])).limit(1))
    if other:
        raise conflict("email_in_use", "Another employee already uses this address to sign in.")
    # Changing the role somebody already has is a decision, also when the new role is the basic one.
    needs_approval = role.elevated or any(r.status == ACTIVE for r in rows)
    may_approve = "identity:access:approve" in principal.permissions
    row = AccessRequest(organization_id=org, employee_id=employee.id, email=email, role_key=role.key, requested_by=principal.subject,
                        status=APPROVED if may_approve or not needs_approval else PENDING)
    if may_approve:
        row.reviewed_by, row.reviewed_at = principal.subject, utcnow()
    db.add(row)
    db.flush()
    record(db, row, principal.subject, "access.requested", x_correlation_id)
    db.commit()
    if row.status == APPROVED:
        wake()
    return dump(row, employee)


@router.post("/requests/{request_id}/review")
def review_access(request_id: str, payload: AccessReviewIn, db: Db, principal: Annotated[Principal, Depends(require_permission("identity:access:approve"))], x_correlation_id: Corr = None):
    row = request_or_404(db, principal, request_id)
    if row.status != PENDING:
        raise conflict("not_waiting_for_approval", "This request is no longer waiting for approval.")
    refuse_own_record(db, principal, row.employee_id)
    if payload.decision == "approve" and employee_of(db, row).status in GONE:
        raise conflict("employee_not_active", "This person is not an active employee.")
    row.status = APPROVED if payload.decision == "approve" else "Rejected"
    row.reviewed_by, row.reviewed_at, row.review_reason, row.note, row.attempts = principal.subject, utcnow(), payload.reason, None, 0
    record(db, row, principal.subject, "access.reviewed", x_correlation_id)
    db.commit()
    wake()
    return dump(row, employee_of(db, row))


@router.post("/requests/{request_id}/withdraw")
def withdraw_access(request_id: str, db: Db, principal: Annotated[Principal, Depends(require_permission("identity:access:request"))], x_correlation_id: Corr = None):
    """Take back an open request. A sent invitation stops working once the background run has cancelled it."""
    row = request_or_404(db, principal, request_id)
    if row.status not in OPEN and row.status != "Failed":
        raise conflict("not_open", "Only an open request can be withdrawn.")
    row.status, row.note = "Cancelled", None  # process() cancels the invitation while invitation_id is set
    record(db, row, principal.subject, "access.withdrawn", x_correlation_id)
    db.commit()
    wake()
    return dump(row, employee_of(db, row))


@router.post("/requests/{request_id}/retry")
def retry_access(request_id: str, db: Db, principal: Annotated[Principal, Depends(require_permission("identity:access:request"))], x_correlation_id: Corr = None):
    """Try a failed request again, or send a new invitation after the old one expired. The approval still counts."""
    row = request_or_404(db, principal, request_id)
    if row.status not in {"Failed", "Expired"}:
        raise conflict("nothing_to_retry", "Only a failed or expired request can be tried again.")
    newest = db.scalar(select(AccessRequest.id).where(AccessRequest.organization_id == row.organization_id, AccessRequest.employee_id == row.employee_id)
                       .order_by(AccessRequest.requested_at.desc()).limit(1))
    if newest != row.id:
        raise conflict("newer_request", "There is a newer request for this person.")
    if employee_of(db, row).status in GONE:
        raise conflict("employee_not_active", "This person is not an active employee.")
    row.status, row.note, row.attempts, row.invitation_id = APPROVED, None, 0, None
    record(db, row, principal.subject, "access.retried", x_correlation_id)
    db.commit()
    wake()
    return dump(row, employee_of(db, row))


@router.post("/requests/{request_id}/remove")
def remove_access(request_id: str, db: Db, principal: Annotated[Principal, Depends(require_permission("identity:access:approve"))], x_correlation_id: Corr = None):
    """End the sign-in access of someone who stays an employee. Leavers lose it by themselves when the exit is completed."""
    row = request_or_404(db, principal, request_id)
    if row.status != ACTIVE:
        raise conflict("not_active", "This person has no active access.")
    refuse_own_record(db, principal, row.employee_id)
    row.status, row.attempts, row.note = REMOVING, 0, None
    record(db, row, principal.subject, "access.removal_requested", x_correlation_id)
    db.commit()
    wake()
    return dump(row, employee_of(db, row))


# ---- provider part (background) ----------------------------------------------------------------------------------------

def process(db: Session, provider) -> dict:
    """One pass over everything that is waiting. Each request is committed on its own, so one failure does not hold up the others."""
    summary = {"changed": 0, "retry": False}
    ids = db.scalars(select(AccessRequest.id).where(AccessRequest.organization_id == provider.organization_id, (AccessRequest.status.in_([APPROVED, INVITED, ACTIVE, REMOVING, PENDING]))
                                                    | ((AccessRequest.status == "Cancelled") & AccessRequest.invitation_id.is_not(None))).order_by(AccessRequest.requested_at)).all()
    for request_id in ids:
        row = db.scalar(select(AccessRequest).where(AccessRequest.id == request_id).with_for_update(skip_locked=True))
        if row is None:
            continue
        before = row.status, row.invitation_id
        try:
            step(db, provider, row)
        except TransientProviderError as exc:  # includes refused credentials: an operator has to fix them, the request keeps waiting
            row.attempts += 1
            row.note = f"Will be tried again: {redact(str(exc))}"[:300]
            log.warning("access_request_retry", extra={"request_id": row.id, "attempts": row.attempts})
            summary["retry"] = summary["retry"] or row.attempts < MAX_ATTEMPTS  # afterwards only the hourly run tries it
        except ProviderError as exc:
            if row.status in {REMOVING, "Cancelled"}:  # never give up on taking access away
                row.note = f"Could not be removed yet: {redact(str(exc))}"[:300]
                log.error("access_removal_failed", extra={"request_id": row.id})
            else:
                fail(db, row, redact(str(exc)))
        except Exception as exc:  # noqa: BLE001 - one broken row must not stop the rest
            db.rollback()
            log.error("access_request_error", extra={"request_id": request_id, "error_type": type(exc).__name__})
            continue
        if (row.status, row.invitation_id) != before:
            summary["changed"] += 1
        db.commit()
    return summary


def fail(db: Session, row: AccessRequest, message: str) -> None:
    row.status, row.note = "Failed", message[:300]
    record(db, row, SYSTEM_ACTOR, "access.failed")
    log.error("access_request_failed", extra={"request_id": row.id})


def step(db: Session, provider, row: AccessRequest) -> None:
    gone = employee_of(db, row).status in GONE
    if row.status == "Cancelled" or (gone and row.status in OPEN):
        if row.invitation_id:
            provider.cancel_invitation(row.invitation_id)
            # Nobody with this address was a member when the invitation went out, so a member now accepted it just before it was withdrawn.
            for subject in provider.members_with_email(row.email):
                if set(provider.roles_of(subject)) <= {ACCESS_ROLES[row.role_key].provider_role}:
                    provider.disable_user(subject)
                    provider.revoke_sessions(subject)
        row.status, row.invitation_id = "Cancelled", None
        return record(db, row, SYSTEM_ACTOR, "access.invitation_cancelled")
    if row.status == REMOVING or (gone and row.status == ACTIVE):
        subject = row.subject
        provider.disable_user(subject)
        provider.revoke_sessions(subject)
        row.status, row.note = "Removed", None
        return record(db, row, SYSTEM_ACTOR, "access.removed")
    if row.status in {PENDING, ACTIVE}:
        return None
    role = ACCESS_ROLES[row.role_key]
    link = known_link(db, row)
    if link and row.status == APPROVED:  # someone who had access before: no new invitation
        if not provider.is_member(link.subject):
            provider.add_member(link.subject)
        return grant(db, provider, row, role, link.subject)
    members = provider.members_with_email(row.email)
    if len(members) > 1:
        raise PermanentProviderError("Several accounts use this address. Remove the unused one in Auth0, then try again")
    if members:
        return grant(db, provider, row, role, members[0])
    if row.status == INVITED:
        expires = row.invitation_expires_at.replace(tzinfo=row.invitation_expires_at.tzinfo or timezone.utc)
        if utcnow() > expires + timedelta(minutes=5):
            row.status, row.note = "Expired", "The invitation was not accepted in time."
            record(db, row, SYSTEM_ACTOR, "access.invitation_expired")
        return None
    waiting = provider.open_invitation(row.email)
    if waiting and waiting[2] == [provider.role_id(role.provider_role)]:  # sent by hand, or by a run that was cut off before it could save
        row.invitation_id, row.invitation_expires_at = waiting[0], waiting[1]
    else:
        if waiting:
            provider.cancel_invitation(waiting[0])
        row.invitation_id, row.invitation_expires_at = provider.invite(row.email, role.provider_role)
    row.status, row.note = INVITED, None
    record(db, row, SYSTEM_ACTOR, "access.invited")


def known_link(db: Session, row: AccessRequest) -> IdentitySubjectLink | None:
    return db.scalar(select(IdentitySubjectLink).where(IdentitySubjectLink.organization_id == row.organization_id, IdentitySubjectLink.employee_id == row.employee_id))


def grant(db: Session, provider, row: AccessRequest, role, subject: str) -> None:
    current = provider.roles_of(subject)
    if set(current) - set(BY_PROVIDER_ROLE):
        raise PermanentProviderError("This account holds a role that ASAA does not manage (for example Owner). Change it in Auth0")
    if set(current) - {role.provider_role} and row.reviewed_by is None:
        row.status = PENDING
        row.note = "This address already has access as " + ", ".join(sorted(BY_PROVIDER_ROLE[name].label for name in current)) + ". Approve to replace it."
        return record(db, row, SYSTEM_ACTOR, "access.approval_needed")
    link = known_link(db, row)
    taken = db.scalar(select(IdentitySubjectLink.employee_id).where(IdentitySubjectLink.organization_id == row.organization_id, IdentitySubjectLink.subject == subject))
    if (taken and taken != row.employee_id) or (link and link.subject != subject):
        raise PermanentProviderError("This account is linked to another employee record")
    provider.set_role(subject, role.provider_role)
    if not link:
        db.add(IdentitySubjectLink(organization_id=row.organization_id, employee_id=row.employee_id, subject=subject, created_by=SYSTEM_ACTOR))
    for old in db.scalars(select(AccessRequest).where(AccessRequest.organization_id == row.organization_id, AccessRequest.employee_id == row.employee_id,
                                                      AccessRequest.status == ACTIVE, AccessRequest.id != row.id)):
        old.status = "Replaced"
    row.status, row.subject, row.note, row.invitation_id = ACTIVE, subject, None, None
    record(db, row, SYSTEM_ACTOR, "access.active")
