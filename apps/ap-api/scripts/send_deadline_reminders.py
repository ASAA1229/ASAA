#!/usr/bin/env python
"""Queue deadline reminders (tasks and milestones due soon or overdue) into the notification outbox, for every organization.

  python scripts/send_deadline_reminders.py                     # one pass (cron / scheduled job)
  python scripts/send_deadline_reminders.py --interval 3600     # worker mode
  python scripts/send_deadline_reminders.py --lead-days 5 --no-overdue

Defaults come from ASAA_AP_REMINDER_LEAD_DAYS and ASAA_AP_REMINDER_OVERDUE_ENABLED. Idempotent: one reminder per item per recipient per day, so
repeat runs are safe. This only queues; delivery is the notification worker's job. The database comes from ASAA_AP_DATABASE_URL or --database-url
(a URL embedding a password is refused).
"""
from __future__ import annotations

import argparse
import sys
import time
from urllib.parse import urlparse

from fastapi import HTTPException


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--database-url")
    parser.add_argument("--interval", type=int, help="repeat every N seconds instead of running once")
    parser.add_argument("--lead-days", type=int)
    parser.add_argument("--no-overdue", action="store_true", help="do not queue overdue reminders")
    args = parser.parse_args(argv)
    if args.database_url and urlparse(args.database_url.replace("postgresql+psycopg://", "postgresql://", 1)).password:
        print("Refusing a database URL that embeds a password: use PGPASSWORD or the ASAA_AP_DATABASE_URL environment variable.", file=sys.stderr)
        return 2
    from asaa_ap.config import get_settings
    from asaa_ap.database import build_session_factory
    from asaa_delivery import reminders
    settings = get_settings()
    lead = settings.reminder_lead_days if args.lead_days is None else args.lead_days
    overdue = settings.reminder_overdue_enabled and not args.no_overdue
    engine, factory = build_session_factory(args.database_url)
    try:
        while True:
            with factory() as session:
                for org in reminders.organizations_with_deadlines(session):
                    try:
                        result = reminders.run_reminders(session, org, lead, overdue)
                    except HTTPException as error:
                        if not (
                            error.status_code == 409
                            and isinstance(error.detail, dict)
                            and error.detail.get("code") == "policy_not_configured"
                            and error.detail.get("policy") == "organization_timezone"
                        ):
                            raise
                        print({
                            "organization": org,
                            "status": "skipped",
                            "reason": "organization_timezone_not_configured",
                        })
                        continue
                    session.commit()
                    print({"organization": org, **result})
            if not args.interval:
                return 0
            time.sleep(args.interval)
    finally:
        engine.dispose()


if __name__ == "__main__":
    sys.exit(main())
