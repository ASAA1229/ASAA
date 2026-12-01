"""Deadline reminders for tasks and milestones, queued through the notification outbox (nothing is sent here; the outbox worker delivers).

For each open task with an assignee and each undelivered/unaccepted milestone with an engagement owner, one notification per item per day per kind:
templates `task.due_soon`, `task.overdue`, `milestone.due_soon`, `milestone.overdue` (an organization without the template gets nothing, as with every
other domain notification). Idempotent: the key is kind:item:date, so running the job several times a day queues each reminder once.
Variables available to templates: item_code, item_title, project_code, due_date, days (until due, or overdue).
"""
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from asaa_ap.org_time import org_today_or_none
from asaa_delivery.models import Engagement, Milestone, Project, Task
from asaa_notifications import service as notifications
from asaa_notifications.models import NotificationMessage

TASK_OPEN = ("Pending", "In Progress")
MILESTONE_OPEN = ("Planned", "Delivered")  # Accepted is complete; a Delivered milestone still awaits client acceptance


def run_reminders(db: Session, org: str, lead_days: int = 3, overdue: bool = True, today: date | None = None, channel: str = "email") -> dict:
    """Queue reminders for one organization in the caller's transaction (the caller commits). Returns counts by kind."""
    on = today or org_today_or_none(db, org) or datetime.now(timezone.utc).date()
    horizon = on + timedelta(days=lead_days)
    counts = {"task.due_soon": 0, "task.overdue": 0, "milestone.due_soon": 0, "milestone.overdue": 0, "already_queued": 0}

    def queue(kind: str, item_id: str, recipient: str, code: str, title: str, project_code: str, due: date):
        key = f"{kind}:{item_id}:{recipient}:{on.isoformat()}"
        if db.scalar(select(NotificationMessage.id).where(NotificationMessage.organization_id == org, NotificationMessage.idempotency_key == key)):
            counts["already_queued"] += 1
            return
        msg = notifications.enqueue(db, org, recipient, kind, {"item_code": code, "item_title": title, "project_code": project_code, "due_date": due.isoformat(),
                                                            "days": str(abs((due - on).days))}, channel=channel, idempotency_key=key)
        if msg is not None:
            counts[kind] += 1

    tasks = db.execute(select(Task, Project.code).join(Project, Project.id == Task.project_id).where(
        Task.organization_id == org, Task.status.in_(TASK_OPEN), Task.assignee_subject.is_not(None), Task.due_date.is_not(None),
        Project.archived.is_(False), Task.due_date <= horizon)).all()
    for t, pcode in tasks:
        if t.due_date >= on:
            queue("task.due_soon", t.id, t.assignee_subject, t.code, t.title, pcode, t.due_date)
        elif overdue:
            queue("task.overdue", t.id, t.assignee_subject, t.code, t.title, pcode, t.due_date)
    milestones = db.execute(select(Milestone, Engagement).join(Engagement, Engagement.id == Milestone.engagement_id).where(
        Milestone.organization_id == org, Milestone.status.in_(MILESTONE_OPEN), Engagement.owner_subject.is_not(None), Milestone.due_date <= horizon,
        Engagement.status.in_(("Active", "On Hold")))).all()
    for m, e in milestones:
        if m.due_date >= on:
            queue("milestone.due_soon", m.id, e.owner_subject, e.code, m.title, e.code, m.due_date)
        elif overdue:
            queue("milestone.overdue", m.id, e.owner_subject, e.code, m.title, e.code, m.due_date)
    return {"as_of": on.isoformat(), "lead_days": lead_days, "overdue_included": overdue, "queued": counts, "total": sum(v for k, v in counts.items() if k != "already_queued")}


def organizations_with_deadlines(db: Session) -> list[str]:
    return sorted(set(db.scalars(select(Task.organization_id).distinct()).all()) | set(db.scalars(select(Milestone.organization_id).distinct()).all()))
