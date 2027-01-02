"""Posting accounts (which ledger account each kind of amount goes to) and the list of documents that are not in the ledger yet.

No new permission: whoever maintains the chart of accounts proposes the posting accounts, and whoever may post journals approves them."""
from datetime import date
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import Field
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from asaa_ap.security import Principal, require_permission
from asaa_ledger.api import Corr, Db, Reason, Strict, _accounts, _check_postable, audit, commit, fetch, journal_view, now
from asaa_ledger.models import GLPostingAccount, GLPostingProfile
from asaa_ledger.posting import AREAS, EVENTS, active_profile, normal_detail, post_document, unposted

router = APIRouter(prefix="/api/v1/gl", tags=["General Ledger"])
PENDING = "Pending Approval"


class AccountChoice(Strict):
    key: str = Field(min_length=1, max_length=40)
    detail: str | None = Field(default=None, max_length=80)
    account_id: str = Field(min_length=1, max_length=36)


class AccountsProposal(Strict):
    start_date: date
    accounts: list[AccountChoice] = Field(min_length=1, max_length=200)


class Review(Reason):
    decision: Literal["approve", "reject"]


class PostDocument(Strict):
    source_event: str = Field(max_length=40)
    source_id: str = Field(min_length=1, max_length=36)
    posting_date: date | None = None


def profile_view(p: GLPostingProfile | None) -> dict | None:
    return p and {"id": p.id, "area": p.area, "start_date": p.start_date, "status": p.status, "created_by": p.created_by, "created_at": p.created_at,
                  "reviewed_by": p.reviewed_by, "reviewed_at": p.reviewed_at, "review_reason": p.review_reason, "ended_by": p.ended_by, "ended_at": p.ended_at,
                  "end_reason": p.end_reason, "accounts": [{"key": a.key, "detail": a.detail, "account_id": a.account_id} for a in p.accounts]}


def _pending(db, org: str, area: str) -> GLPostingProfile | None:
    return db.scalar(select(GLPostingProfile).options(selectinload(GLPostingProfile.accounts)).where(
        GLPostingProfile.organization_id == org, GLPostingProfile.area == area, GLPostingProfile.status == PENDING).limit(1))


def _check_accounts(db, org: str, area: str, chosen: list[tuple[str, str, str]]):
    """(key, detail, account id): known keys, each chosen once, the needed ones present, active postable accounts of a fitting type."""
    label, keys = AREAS[area]
    for key, detail, _ in chosen:
        if key not in keys or (detail and not keys[key].detail):
            raise HTTPException(status_code=422, detail={"code": "unknown_posting_key", "key": key})
    if len({(key, detail) for key, detail, _ in chosen}) != len(chosen):
        raise HTTPException(status_code=422, detail={"code": "duplicate_posting_key", "message": "An account is chosen twice for the same amount."})
    general = {key: account_id for key, detail, account_id in chosen if not detail}
    missing = [spec.label for key, spec in keys.items() if spec.required and key not in general]
    if missing:
        raise HTTPException(status_code=422, detail={"code": "posting_accounts_incomplete", "message": f"{label} also needs an account for: {', '.join(missing)}."})
    found = _accounts(db, org, [account_id for _, _, account_id in chosen])
    _check_postable(found)
    for key, _, account_id in chosen:
        if found[account_id].account_type not in keys[key].account_types:
            raise HTTPException(status_code=422, detail={"code": "posting_account_type", "key": key,
                                                         "message": f"\"{keys[key].label}\" needs an account of type {' or '.join(keys[key].account_types)}; {found[account_id].code} is {found[account_id].account_type}."})
    if "bank" in general and sum(account_id == general["bank"] for _, _, account_id in chosen) > 1:
        raise HTTPException(status_code=422, detail={"code": "bank_account_reused", "message": "The bank or cash account cannot be used for anything else in the same area."})


@router.get("/posting-accounts")
def list_posting_accounts(db: Db, principal: Annotated[Principal, Depends(require_permission("gl:account:read"))]):
    org = principal.organization_id
    return [{"area": area, "label": label, "keys": [{"key": key, "label": spec.label, "account_types": spec.account_types, "required": spec.required, "detail": spec.detail}
                                                     for key, spec in keys.items()],
             "active": profile_view(active_profile(db, org, area)), "pending": profile_view(_pending(db, org, area))} for area, (label, keys) in AREAS.items()]


@router.post("/posting-accounts/{area}", status_code=201)
def propose_posting_accounts(area: str, payload: AccountsProposal, db: Db, principal: Annotated[Principal, Depends(require_permission("gl:account:write"))],
                             x_correlation_id: Corr = None):
    org = principal.organization_id
    if area not in AREAS:
        raise HTTPException(status_code=404, detail="Unknown posting area")
    if _pending(db, org, area):
        raise HTTPException(status_code=409, detail={"code": "posting_accounts_pending", "message": "A proposal for this area is waiting for approval. Approve, reject or withdraw it first."})
    active = active_profile(db, org, area)
    if active and active.start_date != payload.start_date:
        raise HTTPException(status_code=409, detail={"code": "posting_start_fixed", "message": f"Posting for this area started on {active.start_date}; keep that start date when changing accounts."})
    chosen = [(a.key, normal_detail(a.detail), a.account_id) for a in payload.accounts]
    _check_accounts(db, org, area, chosen)
    row = GLPostingProfile(organization_id=org, area=area, start_date=payload.start_date, created_by=principal.subject,
                           accounts=[GLPostingAccount(organization_id=org, key=key, detail=detail, account_id=account_id) for key, detail, account_id in chosen])
    db.add(row)
    db.flush()
    audit(db, principal, "gl_posting_accounts.proposed", "gl_posting_profile", row.id,
          {"area": area, "start_date": str(row.start_date), "accounts": [{"key": key, "detail": detail, "account_id": account_id} for key, detail, account_id in chosen]}, x_correlation_id)
    commit(db, "posting_accounts_conflict")
    return profile_view(row)


@router.post("/posting-accounts/{profile_id}/review")
def review_posting_accounts(profile_id: str, payload: Review, db: Db, principal: Annotated[Principal, Depends(require_permission("gl:journal:post"))],
                            x_correlation_id: Corr = None):
    """The second person's decision. From approval on, every new document of this area posts to these accounts."""
    org = principal.organization_id
    row = fetch(db, GLPostingProfile, profile_id, org, "Posting accounts", lock=True)
    if row.created_by == principal.subject:
        raise HTTPException(status_code=403, detail="The person who proposed the posting accounts cannot decide on them")
    if row.status != PENDING:
        raise HTTPException(status_code=409, detail={"code": "posting_accounts_not_pending"})
    if payload.decision == "approve":
        _check_accounts(db, org, row.area, [(a.key, a.detail, a.account_id) for a in row.accounts])
        previous = active_profile(db, org, row.area)
        if previous:
            previous.status, previous.ended_by, previous.ended_at, previous.end_reason = "Replaced", principal.subject, now(), payload.reason
            db.flush()  # before the new one is Approved: only one may be
    row.status = "Approved" if payload.decision == "approve" else "Rejected"
    row.reviewed_by, row.reviewed_at, row.review_reason = principal.subject, now(), payload.reason
    audit(db, principal, "gl_posting_accounts.reviewed", "gl_posting_profile", row.id, {"area": row.area, "decision": payload.decision, "reason": payload.reason}, x_correlation_id)
    commit(db, "posting_accounts_conflict")
    return profile_view(row)


@router.post("/posting-accounts/{profile_id}/withdraw")
def withdraw_posting_accounts(profile_id: str, db: Db, principal: Annotated[Principal, Depends(require_permission("gl:account:write"))], x_correlation_id: Corr = None):
    row = fetch(db, GLPostingProfile, profile_id, principal.organization_id, "Posting accounts", lock=True)
    if row.created_by != principal.subject:
        raise HTTPException(status_code=403, detail="Only the person who proposed the posting accounts can withdraw them")
    if row.status != PENDING:
        raise HTTPException(status_code=409, detail={"code": "posting_accounts_not_pending"})
    row.status = "Withdrawn"
    audit(db, principal, "gl_posting_accounts.withdrawn", "gl_posting_profile", row.id, {"area": row.area}, x_correlation_id)
    commit(db, "posting_accounts_conflict")
    return profile_view(row)


@router.post("/posting-accounts/{profile_id}/stop")
def stop_posting(profile_id: str, payload: Reason, db: Db, principal: Annotated[Principal, Depends(require_permission("gl:journal:post"))], x_correlation_id: Corr = None):
    """Stop automatic posting for the area. What is already in the ledger stays; the person who proposed the accounts cannot do this."""
    row = fetch(db, GLPostingProfile, profile_id, principal.organization_id, "Posting accounts", lock=True)
    if row.created_by == principal.subject:
        raise HTTPException(status_code=403, detail="The person who proposed the posting accounts cannot stop posting")
    if row.status != "Approved":
        raise HTTPException(status_code=409, detail={"code": "posting_not_active"})
    row.status, row.ended_by, row.ended_at, row.end_reason = "Stopped", principal.subject, now(), payload.reason
    audit(db, principal, "gl_posting_accounts.stopped", "gl_posting_profile", row.id, {"area": row.area, "reason": payload.reason}, x_correlation_id)
    commit(db, "posting_accounts_conflict")
    return profile_view(row)


@router.get("/unposted-documents")
def list_unposted(db: Db, principal: Annotated[Principal, Depends(require_permission("gl:journal:read"))], limit: int = Query(default=100, ge=1, le=200)):
    return unposted(db, principal.organization_id, limit)


@router.post("/unposted-documents/post", status_code=201)
def post_unposted(payload: PostDocument, db: Db, principal: Annotated[Principal, Depends(require_permission("gl:journal:post"))], x_correlation_id: Corr = None):
    """Post one document that is not in the ledger yet. Safe to repeat: a second call answers 409 already_posted. Audited by post_document()."""
    spec = EVENTS.get(payload.source_event)
    if not spec:
        raise HTTPException(status_code=422, detail={"code": "unknown_source_event"})
    row = db.scalar(select(spec.model).where(spec.model.id == payload.source_id, spec.model.organization_id == principal.organization_id,
                                             spec.model.status.in_(spec.statuses)).with_for_update())
    if not row:
        raise HTTPException(status_code=404, detail="Document not found, or it has not reached the step that is posted")
    journal = post_document(db, principal, payload.source_event, row, x_correlation_id, payload.posting_date)
    if journal is None:
        raise HTTPException(status_code=409, detail={"code": "nothing_to_post", "message": "Ledger posting is not active for this area, or the document has no amount."})
    commit(db, "already_posted")
    return journal_view(journal)
