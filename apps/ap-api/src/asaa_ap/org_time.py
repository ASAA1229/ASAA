"""Company time zone (owner policy value, stored on the organization profile). There is no assumed default: when the time zone is not
set (or not a known IANA zone), business-date logic refuses with 409 policy_not_configured or, for read-only reports, reports the value
as not configured."""
from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from asaa_ap.zones import zone_or_none
from asaa_governance.administration import OrganizationProfile


def org_zone(db: Session, org: str) -> ZoneInfo | None:
    return zone_or_none(db.scalar(select(OrganizationProfile.timezone).where(OrganizationProfile.organization_id == org)))


def org_today_or_none(db: Session, org: str, instant: datetime | None = None) -> date | None:
    zone = org_zone(db, org)
    return (instant or datetime.now(timezone.utc)).astimezone(zone).date() if zone else None


def local_today(zone_name: str | None, fallback: date | None, instant: datetime | None = None) -> date | None:
    """The date where a person works; `fallback` (the organization's date) applies when no zone of their own is recorded."""
    zone = zone_or_none(zone_name)
    return (instant or datetime.now(timezone.utc)).astimezone(zone).date() if zone else fallback


def business_today(db: Session, org: str) -> date:
    """The organization's date for records that must also work before a time zone is configured; then the server date applies."""
    return org_today_or_none(db, org) or date.today()


def org_today(db: Session, org: str, instant: datetime | None = None) -> date:
    value = org_today_or_none(db, org, instant)
    if value is None:
        raise HTTPException(status_code=409, detail={"code": "policy_not_configured", "policy": "organization_timezone",
                                                     "message": "The organization time zone is not set (or is not a valid IANA zone) on the organization profile."})
    return value
