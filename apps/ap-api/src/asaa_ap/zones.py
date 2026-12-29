"""IANA time-zone names: one validation rule for every record that stores a zone."""
from typing import Annotated
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import AfterValidator, Field


def zone_or_none(name: str | None) -> ZoneInfo | None:
    if not name:
        return None
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError, OSError):
        return None


def _known(name: str) -> str:
    if zone_or_none(name) is None:
        raise ValueError("must be a known IANA time zone, for example Asia/Kolkata")
    return name


TimeZoneName = Annotated[str, Field(max_length=80), AfterValidator(_known)]
