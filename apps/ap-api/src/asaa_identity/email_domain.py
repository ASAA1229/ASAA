"""Company e-mail addresses such as first.last@company.com. Switched off until the organization owns a domain.

While it is on, a new employee without a work e-mail gets one made from their name, a given one must be on the domain, and access requests only go to
addresses on the domain. ASAA creates the address text only: the mailbox itself must exist at the mail service (Google Workspace, Microsoft 365, ...)."""
import re
import unicodedata
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from asaa_ap.database import get_db
from asaa_ap.models import AuditEvent
from asaa_ap.security import Principal, require_permission
from asaa_identity.models import EmailDomainSettings
from asaa_people.models import Employee

router = APIRouter(prefix="/api/v1/access/email-domain", tags=["Sign-in Access"])
Db = Annotated[Session, Depends(get_db)]
_DOMAIN = re.compile(r"^(?=.{4,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]{0,61}[a-z0-9]$")
# Anyone can open a mailbox at these, so an address there says nothing about the company.
PUBLIC_DOMAINS = {"gmail.com", "googlemail.com", "outlook.com", "hotmail.com", "live.com", "msn.com", "yahoo.com", "yahoo.co.in", "ymail.com", "icloud.com", "me.com",
                  "aol.com", "proton.me", "protonmail.com", "rediffmail.com", "zoho.com", "zohomail.com", "zohomail.in", "gmx.com", "mail.com", "yandex.com"}
FORMATS = {
    "first.last": lambda first, last: ".".join(p for p in (first, last) if p),
    "firstlast": lambda first, last: first + last,
    "f.last": lambda first, last: ".".join(p for p in (first[:1], last) if p),
    "first": lambda first, last: first or last,
}


class EmailDomainWrite(BaseModel):
    model_config = ConfigDict(extra="forbid")
    domain: str | None = Field(default=None, max_length=253)
    address_format: Literal["first.last", "firstlast", "f.last", "first"] = "first.last"
    active: bool = False
    ownership_confirmed: bool = False

    @field_validator("domain")
    @classmethod
    def plain_domain(cls, value):
        value = (value or "").strip().lower().lstrip("@").rstrip(".")
        if not value:
            return None
        if not _DOMAIN.match(value):
            raise ValueError("Enter the domain only, for example company.com")
        if value in PUBLIC_DOMAINS:
            raise ValueError("This is a public mail provider. Enter a domain the company owns")
        return value


def part(name: str) -> str:
    """Letters and digits of a name in plain ASCII: "José María" -> "josemaria"."""
    plain = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]", "", plain)[:30]


def active_domain(db: Session, organization_id: str) -> EmailDomainSettings | None:
    row = db.get(EmailDomainSettings, organization_id)
    return row if row and row.active and row.domain else None


def on_domain(address: str, domain: str) -> bool:
    return address.strip().lower().rpartition("@")[2] == domain


def work_email_for(db: Session, organization_id: str, first_name: str, last_name: str, given: str | None) -> str | None:
    """The address to store for a new employee. Without an active domain it is whatever was entered."""
    given = (given or "").strip() or None
    settings = active_domain(db, organization_id)
    if settings is None:
        return given
    if given:
        if not on_domain(given, settings.domain):
            raise HTTPException(status_code=422, detail={"code": "work_email_not_on_company_domain", "message": f"The work e-mail must end with @{settings.domain}."})
        return given
    base = FORMATS[settings.address_format](part(first_name), part(last_name))
    if not base:
        raise HTTPException(status_code=422, detail={"code": "work_email_needed", "message": "No address can be made from this name. Enter the work e-mail."})
    # Addresses of people who left are never handed to someone else: their mail and accounts would follow.
    taken = set(db.scalars(select(func.lower(Employee.work_email)).where(Employee.organization_id == organization_id, Employee.work_email.is_not(None))).all())
    address, number = f"{base}@{settings.domain}", 1
    while address in taken:
        number += 1
        address = f"{base}{number}@{settings.domain}"
    return address


def dump(row: EmailDomainSettings | None) -> dict:
    if row is None:
        return {"domain": None, "address_format": "first.last", "active": False, "example": None}
    return {"domain": row.domain, "address_format": row.address_format, "active": row.active,
            "example": f"{FORMATS[row.address_format]('asha', 'rao')}@{row.domain}" if row.domain else None}


@router.get("")
def get_email_domain(db: Db, principal: Annotated[Principal, Depends(require_permission("identity:access:read"))]):
    return dump(db.get(EmailDomainSettings, principal.organization_id))


@router.put("")
def put_email_domain(payload: EmailDomainWrite, db: Db, principal: Annotated[Principal, Depends(require_permission("identity:email-domain:write"))],
                     x_correlation_id: Annotated[str | None, Header()] = None):
    if payload.active and not payload.domain:
        raise HTTPException(status_code=422, detail={"code": "domain_needed", "message": "Enter the company domain before turning it on."})
    if payload.active and not payload.ownership_confirmed:
        raise HTTPException(status_code=422, detail={"code": "ownership_not_confirmed", "message": "Confirm that the company owns this domain and that its mailboxes work."})
    row = db.get(EmailDomainSettings, principal.organization_id)
    if row is None:
        row = EmailDomainSettings(organization_id=principal.organization_id)
        db.add(row)
    row.domain, row.address_format, row.active, row.updated_by = payload.domain, payload.address_format, payload.active, principal.subject
    db.add(AuditEvent(organization_id=principal.organization_id, actor_id=principal.subject, action="email_domain.saved", entity_type="organization_email_settings",
                      entity_id=principal.organization_id, details={"domain": payload.domain, "active": payload.active, "address_format": payload.address_format}, correlation_id=x_correlation_id))
    db.commit()
    return dump(row)
