"""Project tasks: CRUD, assignment to people and teams, subtasks, dependencies (cycle-safe), comments, attachments and activity history.

Statuses are Pending, In Progress, Completed and Cancelled. "Overdue" is derived (open and past its due date) and never stored.
A task cannot start or complete while a dependency is open; a parent cannot complete while a subtask is open. Assignees must be the
project manager or a project member. Activity history is read from the audit trail (every mutation writes one). Actual effort is the
sum of approved time entries whose project_reference is the project code and task_reference is the task code.
"""
import re
from datetime import date
from decimal import Decimal
from typing import Annotated, Literal
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from asaa_ap.database import get_db
from asaa_ap.models import AuditEvent
from asaa_ap.org_time import org_today_or_none
from asaa_ap.security import Principal, require_permission
from asaa_delivery.api import CODE, audit, flush_unique, iso, now
from asaa_delivery.models import Attachment, Project, ProjectMember, Task, TaskComment, TaskDependency
from asaa_delivery.projects import load_project, project_clause
from asaa_governance.administration import OrganizationUnit
from asaa_governance.scope import AccessScope, not_found, require_scoped_permission
from asaa_notifications import service as notifications
from asaa_workforce_finance.models import TimeEntry, Timesheet

router = APIRouter(prefix="/api/v1/delivery", tags=["Project Tasks"])
Db = Annotated[Session, Depends(get_db)]
Corr = Annotated[str | None, Header()]
Read = Annotated[Principal, Depends(require_permission("delivery:task:read"))]
Write = Annotated[Principal, Depends(require_permission("delivery:task:write"))]
ReadScope = Annotated[AccessScope, Depends(require_scoped_permission("delivery:task:read"))]
WriteScope = Annotated[AccessScope, Depends(require_scoped_permission("delivery:task:write"))]
Priority = Literal["Low", "Medium", "High", "Critical"]
OPEN = ("Pending", "In Progress")
TRANSITIONS = {"Pending": {"In Progress", "Completed", "Cancelled"}, "In Progress": {"Pending", "Completed", "Cancelled"},
               "Completed": {"In Progress"}, "Cancelled": {"Pending"}}


class TaskIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    code: str = Field(pattern=CODE)
    title: str = Field(min_length=3, max_length=200)
    description: str | None = Field(default=None, max_length=4000)
    priority: Priority = "Medium"
    assignee_subject: str | None = Field(default=None, min_length=1, max_length=128)
    team_unit_id: str | None = Field(default=None, min_length=1, max_length=36)
    due_date: date | None = None
    estimated_hours: Decimal | None = Field(default=None, ge=0, le=100000, max_digits=9, decimal_places=2)
    parent_task_id: str | None = Field(default=None, min_length=1, max_length=36)


class TaskPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str | None = Field(default=None, min_length=3, max_length=200)
    description: str | None = Field(default=None, max_length=4000)
    priority: Priority | None = None
    assignee_subject: str | None = Field(default=None, min_length=1, max_length=128)
    team_unit_id: str | None = Field(default=None, min_length=1, max_length=36)
    due_date: date | None = None
    estimated_hours: Decimal | None = Field(default=None, ge=0, le=100000, max_digits=9, decimal_places=2)


class TaskStatusIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: Literal["Pending", "In Progress", "Completed", "Cancelled"]
    reason: str | None = Field(default=None, max_length=500)


class DependencyIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    depends_on_task_id: str = Field(min_length=1, max_length=36)


class CommentIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    body: str = Field(min_length=1, max_length=4000)


class AttachmentIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    file_name: str = Field(min_length=1, max_length=200, pattern=r"^[^\x00-\x1f\x7f/\\]+$")
    storage_reference: str = Field(min_length=1, max_length=500)
    content_type: str | None = Field(default=None, max_length=120)
    size_bytes: int | None = Field(default=None, ge=0, le=1_073_741_824)

    @field_validator("storage_reference")
    @classmethod
    def plain_storage_key(cls, value: str):
        """A key in approved storage: no traversal, no control characters, no link carrying credentials or a signed query string."""
        if ".." in value.replace("\\", "/").split("/") or re.search(r"[\x00-\x1f\x7f\\]", value):
            raise ValueError("storage_reference must be a plain storage key")
        if "://" in value.lower():
            parsed = urlparse(value)
            if parsed.scheme not in {"private-object", "https", "s3", "gs", "az"} or parsed.username or parsed.password or parsed.query or parsed.fragment:
                raise ValueError("storage_reference must not carry credentials, a signed query string or an insecure scheme")
        return value


def hrs(value) -> str:
    return str(Decimal(str(value)).quantize(Decimal("0.01")))


def today(db: Session, org: str) -> date:
    return org_today_or_none(db, org) or date.today()  # without an organization time zone the UTC date is the basis


def is_overdue(task: Task, on: date) -> bool:
    return task.status in OPEN and task.due_date is not None and task.due_date < on


def actual_hours(db: Session, project: Project, task_code: str) -> Decimal:
    value = db.scalar(select(func.coalesce(func.sum(TimeEntry.hours), 0)).join(Timesheet, Timesheet.id == TimeEntry.timesheet_id)
                      .where(TimeEntry.organization_id == project.organization_id, Timesheet.status == "Approved",
                             TimeEntry.project_reference == project.code, TimeEntry.task_reference == task_code))
    return Decimal(str(value))


def dump_task(db: Session, t: Task, project: Project, on: date, detail: bool = False) -> dict:
    out = {"id": t.id, "project_id": t.project_id, "project_code": project.code, "parent_task_id": t.parent_task_id, "code": t.code, "title": t.title,
           "description": t.description, "status": t.status, "overdue": is_overdue(t, on), "priority": t.priority, "assignee_subject": t.assignee_subject,
           "team_unit_id": t.team_unit_id, "due_date": iso(t.due_date), "estimated_hours": hrs(t.estimated_hours) if t.estimated_hours is not None else None,
           "actual_hours": hrs(actual_hours(db, project, t.code)), "completed_at": iso(t.completed_at), "created_by": t.created_by}
    if detail:
        out["depends_on"] = list(db.scalars(select(TaskDependency.depends_on_task_id).where(TaskDependency.task_id == t.id)).all())
        out["subtasks"] = [{"id": s.id, "code": s.code, "title": s.title, "status": s.status}
                           for s in db.scalars(select(Task).where(Task.parent_task_id == t.id).order_by(Task.code)).all()]
    return out


def load_task(db: Session, task_id: str, principal: Principal, scope: AccessScope, lock: bool = False) -> tuple[Task, Project]:
    stmt = select(Task).where(Task.id == task_id, Task.organization_id == principal.organization_id,
                              Task.project_id.in_(select(Project.id).where(project_clause(scope))))
    task = db.scalar(stmt.with_for_update() if lock else stmt)
    if not task:
        raise not_found("Task")
    return task, db.get(Project, task.project_id)


def require_assignee(db: Session, project: Project, subject: str | None):
    if subject is None or subject == project.manager_subject:
        return
    if not db.scalar(select(ProjectMember.id).where(ProjectMember.project_id == project.id, ProjectMember.subject == subject)):
        raise HTTPException(status_code=422, detail={"code": "assignee_not_project_member"})


def require_team(db: Session, org: str, unit_id: str | None):
    if unit_id and not db.scalar(select(OrganizationUnit.id).where(OrganizationUnit.id == unit_id, OrganizationUnit.organization_id == org)):
        raise HTTPException(status_code=422, detail={"code": "team_not_found"})


def require_open_project(project: Project):
    if project.archived or project.status == "Closed":
        raise HTTPException(status_code=409, detail={"code": "project_closed_or_archived"})


def notify_assignment(db: Session, principal: Principal, task: Task, project: Project, corr: str | None):
    if task.assignee_subject and task.assignee_subject != principal.subject:
        notifications.enqueue(db, principal.organization_id, task.assignee_subject, "task.assigned",
                              {"task_code": task.code, "task_title": task.title, "project_code": project.code, "due_date": iso(task.due_date) or "none"},
                              idempotency_key=f"task.assigned:{task.id}:{task.assignee_subject}", correlation_id=corr)


@router.post("/projects/{project_id}/tasks", status_code=201)
def create_task(project_id: str, payload: TaskIn, db: Db, principal: Write, scope: WriteScope, x_correlation_id: Corr = None):
    project = load_project(db, project_id, principal, scope)
    require_open_project(project)
    require_assignee(db, project, payload.assignee_subject)
    require_team(db, principal.organization_id, payload.team_unit_id)
    if payload.parent_task_id:
        parent = db.scalar(select(Task).where(Task.id == payload.parent_task_id, Task.organization_id == principal.organization_id))
        if not parent or parent.project_id != project.id:
            raise HTTPException(status_code=422, detail={"code": "parent_task_not_in_project"})
        if parent.parent_task_id:
            raise HTTPException(status_code=422, detail={"code": "subtask_depth_exceeded", "message": "Subtasks can be nested one level only"})
    task = Task(organization_id=principal.organization_id, project_id=project.id, created_by=principal.subject, status="Pending", **payload.model_dump())
    db.add(task)
    flush_unique(db, "task_code_exists")
    audit(db, principal, "task.created", "dlv_task", task.id, {"project_id": project.id, "code": task.code, "assignee": task.assignee_subject}, x_correlation_id)
    notify_assignment(db, principal, task, project, x_correlation_id)
    db.commit()
    return dump_task(db, task, project, today(db, principal.organization_id), detail=True)


@router.get("/tasks")
def list_tasks(db: Db, principal: Read, scope: ReadScope, project_id: str | None = None, assignee: str | None = None, status: str | None = None,
               mine: bool = False, team_unit_id: str | None = None):
    org = principal.organization_id
    on = today(db, org)
    stmt = select(Task, Project).join(Project, Project.id == Task.project_id).where(Task.organization_id == org, project_clause(scope))
    if project_id:
        stmt = stmt.where(Task.project_id == project_id)
    if mine:
        stmt = stmt.where(Task.assignee_subject == principal.subject)
    elif assignee:
        stmt = stmt.where(Task.assignee_subject == assignee)
    if team_unit_id:
        stmt = stmt.where(Task.team_unit_id == team_unit_id)
    if status == "Overdue":
        stmt = stmt.where(Task.status.in_(OPEN), Task.due_date < on)
    elif status:
        stmt = stmt.where(Task.status == status)
    return [dump_task(db, t, p, on) for t, p in db.execute(stmt.order_by(Task.due_date.is_(None), Task.due_date, Task.code).limit(500)).all()]


@router.get("/tasks/{task_id}")
def get_task(task_id: str, db: Db, principal: Read, scope: ReadScope):
    task, project = load_task(db, task_id, principal, scope)
    return dump_task(db, task, project, today(db, principal.organization_id), detail=True)


@router.patch("/tasks/{task_id}")
def update_task(task_id: str, payload: TaskPatch, db: Db, principal: Write, scope: WriteScope, x_correlation_id: Corr = None):
    task, project = load_task(db, task_id, principal, scope, lock=True)
    require_open_project(project)
    changes = {k: getattr(payload, k) for k in payload.model_fields_set}
    if not changes:
        raise HTTPException(status_code=422, detail={"code": "no_changes"})
    if "title" in changes and changes["title"] is None:
        raise HTTPException(status_code=422, detail={"code": "title_required"})
    if "priority" in changes and changes["priority"] is None:
        raise HTTPException(status_code=422, detail={"code": "priority_required"})
    if task.status in ("Completed", "Cancelled"):
        raise HTTPException(status_code=409, detail={"code": "task_closed", "status": task.status})
    if "assignee_subject" in changes:
        require_assignee(db, project, changes["assignee_subject"])
    if "team_unit_id" in changes:
        require_team(db, principal.organization_id, changes["team_unit_id"])
    reassigned = "assignee_subject" in changes and changes["assignee_subject"] != task.assignee_subject
    before = {k: (str(getattr(task, k)) if getattr(task, k) is not None else None) for k in changes}
    for k, v in changes.items():
        setattr(task, k, v)
    audit(db, principal, "task.updated", "dlv_task", task.id, {"before": before, "after": {k: (str(v) if v is not None else None) for k, v in changes.items()}}, x_correlation_id)
    if reassigned:
        notify_assignment(db, principal, task, project, x_correlation_id)
    db.commit()
    return dump_task(db, task, project, today(db, principal.organization_id), detail=True)


@router.post("/tasks/{task_id}/status")
def change_task_status(task_id: str, payload: TaskStatusIn, db: Db, principal: Write, scope: WriteScope, x_correlation_id: Corr = None):
    task, project = load_task(db, task_id, principal, scope, lock=True)
    if payload.status not in TRANSITIONS[task.status]:
        raise HTTPException(status_code=409, detail={"code": "invalid_transition", "from": task.status, "to": payload.status})
    require_open_project(project)
    if payload.status in ("In Progress", "Completed"):
        blockers = db.scalars(select(Task.code).join(TaskDependency, TaskDependency.depends_on_task_id == Task.id)
                              .where(TaskDependency.task_id == task.id, Task.status != "Completed")).all()
        if blockers:
            raise HTTPException(status_code=409, detail={"code": "dependencies_incomplete", "blocked_by": sorted(blockers)})
    if payload.status == "Completed":
        open_children = db.scalars(select(Task.code).where(Task.parent_task_id == task.id, Task.status.in_(OPEN))).all()
        if open_children:
            raise HTTPException(status_code=409, detail={"code": "subtasks_open", "open_subtasks": sorted(open_children)})
    if payload.status == "Cancelled" and not payload.reason:
        raise HTTPException(status_code=422, detail={"code": "reason_required"})
    previous, task.status = task.status, payload.status
    task.completed_at = now() if payload.status == "Completed" else None
    audit(db, principal, "task.status_changed", "dlv_task", task.id, {"from": previous, "to": payload.status, "reason": payload.reason}, x_correlation_id)
    db.commit()
    return dump_task(db, task, project, today(db, principal.organization_id), detail=True)


def reaches(db: Session, start: str, target: str) -> bool:
    """True when `target` is reachable from `start` by following depends-on edges."""
    seen, stack = set(), [start]
    while stack:
        node = stack.pop()
        if node == target:
            return True
        if node in seen:
            continue
        seen.add(node)
        stack.extend(db.scalars(select(TaskDependency.depends_on_task_id).where(TaskDependency.task_id == node)).all())
    return False


@router.post("/tasks/{task_id}/dependencies", status_code=201)
def add_dependency(task_id: str, payload: DependencyIn, db: Db, principal: Write, scope: WriteScope, x_correlation_id: Corr = None):
    task, project = load_task(db, task_id, principal, scope, lock=True)
    require_open_project(project)
    other, _ = load_task(db, payload.depends_on_task_id, principal, scope)
    if other.project_id != task.project_id:
        raise HTTPException(status_code=422, detail={"code": "dependency_other_project"})
    if other.id == task.id or reaches(db, other.id, task.id):
        raise HTTPException(status_code=409, detail={"code": "dependency_cycle"})
    db.add(TaskDependency(organization_id=principal.organization_id, task_id=task.id, depends_on_task_id=other.id))
    flush_unique(db, "dependency_exists")
    audit(db, principal, "task.dependency_added", "dlv_task", task.id, {"depends_on": other.id, "depends_on_code": other.code}, x_correlation_id)
    db.commit()
    return dump_task(db, task, project, today(db, principal.organization_id), detail=True)


@router.delete("/tasks/{task_id}/dependencies/{depends_on_task_id}")
def remove_dependency(task_id: str, depends_on_task_id: str, db: Db, principal: Write, scope: WriteScope, x_correlation_id: Corr = None):
    task, project = load_task(db, task_id, principal, scope, lock=True)
    row = db.scalar(select(TaskDependency).where(TaskDependency.task_id == task.id, TaskDependency.depends_on_task_id == depends_on_task_id))
    if not row:
        raise HTTPException(status_code=404, detail="Dependency not found")
    db.delete(row)
    audit(db, principal, "task.dependency_removed", "dlv_task", task.id, {"depends_on": depends_on_task_id}, x_correlation_id)
    db.commit()
    return dump_task(db, task, project, today(db, principal.organization_id), detail=True)


@router.post("/tasks/{task_id}/comments", status_code=201)
def add_comment(task_id: str, payload: CommentIn, db: Db, principal: Write, scope: WriteScope, x_correlation_id: Corr = None):
    task, _ = load_task(db, task_id, principal, scope)
    row = TaskComment(organization_id=principal.organization_id, task_id=task.id, author_subject=principal.subject, body=payload.body)
    db.add(row)
    db.flush()
    audit(db, principal, "task.commented", "dlv_task", task.id, {"comment_id": row.id}, x_correlation_id)
    db.commit()
    return {"id": row.id, "task_id": task.id, "author_subject": row.author_subject, "body": row.body, "created_at": iso(row.created_at)}


@router.get("/tasks/{task_id}/comments")
def list_comments(task_id: str, db: Db, principal: Read, scope: ReadScope):
    task, _ = load_task(db, task_id, principal, scope)
    rows = db.scalars(select(TaskComment).where(TaskComment.task_id == task.id).order_by(TaskComment.created_at, TaskComment.id).limit(500)).all()
    return [{"id": c.id, "author_subject": c.author_subject, "body": c.body, "created_at": iso(c.created_at)} for c in rows]


@router.get("/tasks/{task_id}/activity")
def task_activity(task_id: str, db: Db, principal: Read, scope: ReadScope):
    task, _ = load_task(db, task_id, principal, scope)
    rows = db.scalars(select(AuditEvent).where(AuditEvent.organization_id == principal.organization_id, AuditEvent.entity_type == "dlv_task",
                                               AuditEvent.entity_id == task.id).order_by(AuditEvent.created_at, AuditEvent.id).limit(500)).all()
    return [{"action": a.action, "actor": a.actor_id, "at": iso(a.created_at), "details": a.details} for a in rows]


def dump_attachment(a: Attachment) -> dict:
    return {"id": a.id, "entity_type": a.entity_type, "entity_id": a.entity_id, "file_name": a.file_name, "storage_reference": a.storage_reference,
            "content_type": a.content_type, "size_bytes": a.size_bytes, "uploaded_by": a.uploaded_by, "uploaded_at": iso(a.uploaded_at)}


@router.post("/tasks/{task_id}/attachments", status_code=201)
def attach_to_task(task_id: str, payload: AttachmentIn, db: Db, principal: Write, scope: WriteScope, x_correlation_id: Corr = None):
    task, _ = load_task(db, task_id, principal, scope)
    row = Attachment(organization_id=principal.organization_id, entity_type="task", entity_id=task.id, uploaded_by=principal.subject, **payload.model_dump())
    db.add(row)
    db.flush()
    audit(db, principal, "task.attachment_added", "dlv_task", task.id, {"attachment_id": row.id, "file_name": row.file_name}, x_correlation_id)
    db.commit()
    return dump_attachment(row)


@router.get("/tasks/{task_id}/attachments")
def task_attachments(task_id: str, db: Db, principal: Read, scope: ReadScope):
    task, _ = load_task(db, task_id, principal, scope)
    return [dump_attachment(a) for a in db.scalars(select(Attachment).where(Attachment.entity_type == "task", Attachment.entity_id == task.id,
                                                                            Attachment.organization_id == principal.organization_id).order_by(Attachment.uploaded_at)).all()]


@router.delete("/tasks/{task_id}/attachments/{attachment_id}")
def remove_task_attachment(task_id: str, attachment_id: str, db: Db, principal: Write, scope: WriteScope, x_correlation_id: Corr = None):
    task, _ = load_task(db, task_id, principal, scope)
    row = db.scalar(select(Attachment).where(Attachment.id == attachment_id, Attachment.entity_type == "task", Attachment.entity_id == task.id,
                                             Attachment.organization_id == principal.organization_id))
    if not row:
        raise HTTPException(status_code=404, detail="Attachment not found")
    db.delete(row)
    audit(db, principal, "task.attachment_removed", "dlv_task", task.id, {"attachment_id": attachment_id}, x_correlation_id)
    db.commit()
    return {"removed": attachment_id}
