"""Project management and tasks: project edit/archive/members/attachments, tasks (assignment, subtasks, dependencies, comments, activity),
dashboard, utilization, role denials, data scope and the end-to-end project -> tasks -> time -> approval -> invoice workflow.
All data is TEMPORARY / TEST DATA."""
from datetime import date, timedelta

import pytest
from sqlalchemy import select

from asaa_ap.database import get_db
from asaa_ap.models import AuditEvent
from asaa_ap.security import Principal, get_principal
from asaa_notifications.models import NotificationMessage
from test_projects_billing import D, PERMS, act, approved_time, run_body, setup_project

TASK_PERMS = PERMS | {"delivery:task:read", "delivery:task:write", "audit:read", "notification:template:write"}
D0 = date.today()
YESTERDAY = (D0 - timedelta(days=1)).isoformat()
NEXT_WEEK = (D0 + timedelta(days=7)).isoformat()
B = "/api/v1/delivery"


@pytest.fixture
def db(client):
    session = next(client.app.dependency_overrides[get_db]())
    yield session
    session.close()


def pm(client, subject="pm"):
    act(client, subject, TASK_PERMS)


@pytest.fixture
def proj(client):
    pm(client)
    cust, eng, p = setup_project(client, code="PRJ-T")
    pm(client)
    assert client.post(f"{B}/projects/{p['id']}/members", json={"subject": "dev1", "role": "Developer"}).status_code == 201
    assert client.post(f"{B}/projects/{p['id']}/members", json={"subject": "dev2"}).status_code == 201
    return p


def new_task(client, project, code, **kw):
    r = client.post(f"{B}/projects/{project['id']}/tasks", json={"code": code, "title": f"TEST DATA task {code}", **kw})
    assert r.status_code == 201, r.text
    return r.json()


# ---- projects ---------------------------------------------------------------------------------------------------------------

def test_project_edit_priority_dates_and_validation(client, proj):
    pm(client)
    r = client.patch(f"{B}/projects/{proj['id']}", json={"priority": "High", "start_date": D, "due_date": NEXT_WEEK, "description": "TEST DATA scope"})
    assert r.status_code == 200 and r.json()["priority"] == "High" and r.json()["due_date"] == NEXT_WEEK
    assert client.patch(f"{B}/projects/{proj['id']}", json={"due_date": YESTERDAY, "start_date": D}).status_code == 422
    assert client.patch(f"{B}/projects/{proj['id']}", json={}).json()["detail"]["code"] == "no_changes"
    assert client.patch(f"{B}/projects/{proj['id']}", json={"name": None}).status_code == 422
    assert client.patch(f"{B}/projects/{proj['id']}", json={"priority": "Urgent"}).status_code == 422
    assert client.patch(f"{B}/projects/{proj['id']}", json={"hourly_rate": "1"}).status_code == 422  # rate is not editable here
    act(client, "writer", TASK_PERMS - {"delivery:project:manage"})
    assert client.patch(f"{B}/projects/{proj['id']}", json={"manager_subject": "someone"}).status_code == 403


def test_project_create_accepts_dates_and_priority_and_rejects_bad_dates(client):
    pm(client)
    cust = client.post("/api/v1/ar/customers", json={"legal_name": "TEST DATA Client", "email": "c@example.test", "customer_code": "TD-C2"}).json()
    eng = client.post(f"{B}/engagements", json={"code": "ENG-T2", "title": "TEST DATA engagement", "customer_id": cust["id"], "start_date": D, "currency": "INR"}).json()
    act(client, "pm2", TASK_PERMS)
    client.post(f"{B}/engagements/{eng['id']}/status", json={"status": "Active", "reason": "go live"})
    pm(client)
    bad = client.post(f"{B}/projects", json={"code": "P-BAD", "name": "TEST DATA bad", "engagement_id": eng["id"], "start_date": D, "due_date": YESTERDAY})
    assert bad.status_code == 422
    ok = client.post(f"{B}/projects", json={"code": "P-OK", "name": "TEST DATA ok", "engagement_id": eng["id"], "priority": "Critical", "start_date": D, "due_date": NEXT_WEEK})
    assert ok.status_code == 201 and ok.json()["priority"] == "Critical" and ok.json()["archived"] is False


def test_members_overview_progress_and_milestones(client, proj, db):
    pm(client)
    assert client.post(f"{B}/projects/{proj['id']}/members", json={"subject": "dev1"}).json()["detail"]["code"] == "already_a_member"
    assert client.post(f"{B}/projects/{proj['id']}/members", json={"subject": "pm"}).status_code == 409  # the manager is implicit
    t1, t2, t3 = (new_task(client, proj, f"T{i}", assignee_subject="dev1") for i in (1, 2, 3))
    assert client.post(f"{B}/tasks/{t1['id']}/status", json={"status": "Completed"}).status_code == 200
    assert client.post(f"{B}/tasks/{t3['id']}/status", json={"status": "Cancelled", "reason": "dropped"}).status_code == 200
    ov = client.get(f"{B}/projects/{proj['id']}/overview").json()
    assert ov["progress_pct"] == 50.0 and ov["tasks_by_status"] == {"Completed": 1, "Pending": 1, "Cancelled": 1}
    assert {m["subject"] for m in ov["members"]} == {"pm", "dev1", "dev2"} and ov["overdue"] is False
    # milestones come from the engagement; completion = client-accepted
    eng_id = proj["engagement_id"]
    ms = client.post(f"{B}/engagements/{eng_id}/milestones", json={"title": "TEST DATA milestone", "due_date": YESTERDAY, "deliverable": "report"})
    assert ms.status_code == 201, ms.text
    ov = client.get(f"{B}/projects/{proj['id']}/overview").json()
    assert ov["milestones"][0]["complete"] is False and ov["milestones"][0]["overdue"] is True
    # a member with an open task cannot be removed
    assert client.delete(f"{B}/projects/{proj['id']}/members/dev2").status_code == 200
    assert client.delete(f"{B}/projects/{proj['id']}/members/dev1").status_code == 409  # t2 is still open
    assert client.delete(f"{B}/projects/{proj['id']}/members/nobody").status_code == 404


def test_project_overdue_flag_and_archive_rules(client, proj):
    pm(client)
    client.patch(f"{B}/projects/{proj['id']}", json={"start_date": (D0 - timedelta(days=9)).isoformat(), "due_date": YESTERDAY})
    assert client.get(f"{B}/projects/{proj['id']}/overview").json()["overdue"] is True
    assert client.post(f"{B}/projects/{proj['id']}/archive", json={"archived": True, "reason": "wrap up"}).json()["detail"]["code"] == "close_project_before_archive"
    t = new_task(client, proj, "T1")
    act(client, "closer", TASK_PERMS)
    assert client.post(f"{B}/projects/{proj['id']}/status", json={"status": "Closed", "reason": "finished"}).status_code == 200
    pm(client)
    assert client.post(f"{B}/projects/{proj['id']}/archive", json={"archived": True, "reason": "wrap up"}).json()["detail"]["code"] == "open_tasks_exist"
    assert client.post(f"{B}/projects/{proj['id']}/members", json={"subject": "late"}).status_code == 409  # closed project
    assert client.post(f"{B}/tasks/{t['id']}/status", json={"status": "Completed"}).status_code == 409  # closed project locks tasks
    assert client.get(f"{B}/projects/{proj['id']}/overview").json()["overdue"] is False  # closed is not overdue


def test_archive_hides_from_default_list_and_can_be_reversed(client):
    pm(client)
    cust, eng, p = setup_project(client, code="PRJ-ARC")
    pm(client)
    act(client, "closer", TASK_PERMS)
    client.post(f"{B}/projects/{p['id']}/status", json={"status": "Closed", "reason": "finished"})
    pm(client)
    assert client.post(f"{B}/projects/{p['id']}/archive", json={"archived": True, "reason": "end of year"}).json()["archived"] is True
    assert [x["id"] for x in client.get(f"{B}/projects").json()] == []
    assert [x["id"] for x in client.get(f"{B}/projects?include_archived=true").json()] == [p["id"]]
    assert client.patch(f"{B}/projects/{p['id']}", json={"name": "TEST DATA renamed"}).status_code == 409
    assert client.post(f"{B}/projects/{p['id']}/archive", json={"archived": False, "reason": "reopened"}).json()["archived"] is False
    assert [x["id"] for x in client.get(f"{B}/projects").json()] == [p["id"]]


def test_project_attachments_metadata_only_and_safe_references(client, proj):
    pm(client)
    ok = client.post(f"{B}/projects/{proj['id']}/attachments", json={"file_name": "spec.pdf", "storage_reference": "private-object://tenant/spec.pdf", "content_type": "application/pdf", "size_bytes": 10})
    assert ok.status_code == 201
    for bad in ("../etc/passwd", "https://u:p@host/x", "https://host/x?sig=abc", "http://host/x", "private-object://a\\b"):
        assert client.post(f"{B}/projects/{proj['id']}/attachments", json={"file_name": "x.pdf", "storage_reference": bad}).status_code == 422, bad
    assert client.post(f"{B}/projects/{proj['id']}/attachments", json={"file_name": "../x.pdf", "storage_reference": "k"}).status_code == 422
    assert [a["file_name"] for a in client.get(f"{B}/projects/{proj['id']}/attachments").json()] == ["spec.pdf"]
    assert client.delete(f"{B}/projects/{proj['id']}/attachments/{ok.json()['id']}").status_code == 200
    assert client.get(f"{B}/projects/{proj['id']}/attachments").json() == []


# ---- tasks ------------------------------------------------------------------------------------------------------------------

def test_task_crud_assignment_validation_and_activity(client, proj, db):
    pm(client)
    t = new_task(client, proj, "T1", assignee_subject="dev1", priority="High", due_date=NEXT_WEEK, estimated_hours="12.5", description="TEST DATA body")
    assert t["status"] == "Pending" and t["overdue"] is False and t["estimated_hours"] == "12.50" and t["actual_hours"] == "0.00"
    assert client.post(f"{B}/projects/{proj['id']}/tasks", json={"code": "T1", "title": "TEST DATA dup"}).json()["detail"]["code"] == "task_code_exists"
    assert client.post(f"{B}/projects/{proj['id']}/tasks", json={"code": "T9", "title": "TEST DATA x", "assignee_subject": "stranger"}).json()["detail"]["code"] == "assignee_not_project_member"
    assert client.post(f"{B}/projects/{proj['id']}/tasks", json={"code": "T9", "title": "TEST DATA x", "team_unit_id": "nope"}).json()["detail"]["code"] == "team_not_found"
    assert client.post(f"{B}/projects/{proj['id']}/tasks", json={"code": "T9", "title": "TEST DATA x", "estimated_hours": "-1"}).status_code == 422
    assert client.post(f"{B}/projects/{proj['id']}/tasks", json={"code": "T9", "title": "TEST DATA x", "bogus": 1}).status_code == 422
    assert client.post(f"{B}/projects/{proj['id']}/tasks", json={"code": "bad code!", "title": "TEST DATA x"}).status_code == 422
    assert client.post(f"{B}/projects/{proj['id']}/tasks", json={"code": "T9", "title": "TEST DATA x", "priority": "Whenever"}).status_code == 422
    # the project manager can be assigned without being a listed member
    assert new_task(client, proj, "T2", assignee_subject="pm")["assignee_subject"] == "pm"
    up = client.patch(f"{B}/tasks/{t['id']}", json={"assignee_subject": "dev2", "priority": "Critical", "due_date": None})
    assert up.status_code == 200 and up.json()["assignee_subject"] == "dev2" and up.json()["due_date"] is None
    assert client.patch(f"{B}/tasks/{t['id']}", json={"title": None}).status_code == 422
    assert client.patch(f"{B}/tasks/{t['id']}", json={}).status_code == 422
    assert client.post(f"{B}/tasks/{t['id']}/status", json={"status": "In Progress"}).status_code == 200
    done = client.post(f"{B}/tasks/{t['id']}/status", json={"status": "Completed"}).json()
    assert done["status"] == "Completed" and done["completed_at"]
    assert client.patch(f"{B}/tasks/{t['id']}", json={"title": "TEST DATA late edit"}).json()["detail"]["code"] == "task_closed"
    assert client.post(f"{B}/tasks/{t['id']}/status", json={"status": "Cancelled", "reason": "x"}).status_code == 409  # Completed cannot be cancelled
    assert client.post(f"{B}/tasks/{t['id']}/status", json={"status": "In Progress"}).status_code == 200  # reopen
    acts = client.get(f"{B}/tasks/{t['id']}/activity").json()
    assert sorted(a["action"] for a in acts) == ["task.created", "task.status_changed", "task.status_changed", "task.status_changed", "task.updated"]
    updated = next(a for a in acts if a["action"] == "task.updated")  # same-second events share a timestamp, so order is not asserted here
    assert updated["details"]["before"]["assignee_subject"] == "dev1" and updated["details"]["after"]["assignee_subject"] == "dev2" and updated["actor"] == "pm"
    assert client.get(f"{B}/tasks/does-not-exist").status_code == 404


def test_task_filters_overdue_and_mine(client, proj):
    pm(client)
    late = new_task(client, proj, "LATE", assignee_subject="dev1", due_date=YESTERDAY)
    new_task(client, proj, "OK", assignee_subject="dev2", due_date=NEXT_WEEK)
    done = new_task(client, proj, "DONE", assignee_subject="dev1", due_date=YESTERDAY)
    client.post(f"{B}/tasks/{done['id']}/status", json={"status": "Completed"})
    assert late["overdue"] is True and client.get(f"{B}/tasks/{late['id']}").json()["overdue"] is True
    assert [t["code"] for t in client.get(f"{B}/tasks?status=Overdue").json()] == ["LATE"]  # completed work is never overdue
    assert [t["code"] for t in client.get(f"{B}/tasks?assignee=dev2").json()] == ["OK"]
    assert {t["code"] for t in client.get(f"{B}/tasks?project_id={proj['id']}&status=Completed").json()} == {"DONE"}
    act(client, "dev1", TASK_PERMS)
    assert {t["code"] for t in client.get(f"{B}/tasks?mine=true").json()} == {"LATE", "DONE"}


def test_subtasks_and_completion_rules(client, proj):
    pm(client)
    parent = new_task(client, proj, "PAR")
    child = new_task(client, proj, "CH1", parent_task_id=parent["id"])
    assert client.post(f"{B}/projects/{proj['id']}/tasks", json={"code": "GC", "title": "TEST DATA deep", "parent_task_id": child["id"]}).json()["detail"]["code"] == "subtask_depth_exceeded"
    assert client.post(f"{B}/projects/{proj['id']}/tasks", json={"code": "GC", "title": "TEST DATA ghost", "parent_task_id": "nope"}).json()["detail"]["code"] == "parent_task_not_in_project"
    blocked = client.post(f"{B}/tasks/{parent['id']}/status", json={"status": "Completed"})
    assert blocked.status_code == 409 and blocked.json()["detail"]["open_subtasks"] == ["CH1"]
    assert client.get(f"{B}/tasks/{parent['id']}").json()["subtasks"][0]["code"] == "CH1"
    client.post(f"{B}/tasks/{child['id']}/status", json={"status": "Completed"})
    assert client.post(f"{B}/tasks/{parent['id']}/status", json={"status": "Completed"}).status_code == 200
    assert client.post(f"{B}/tasks/{child['id']}/status", json={"status": "Cancelled"}).status_code == 409  # not a legal transition from Completed


def test_dependencies_block_progress_and_prevent_cycles(client, proj):
    pm(client)
    a, b, c = (new_task(client, proj, code) for code in ("A", "B", "C"))
    assert client.post(f"{B}/tasks/{b['id']}/dependencies", json={"depends_on_task_id": a["id"]}).status_code == 201  # B after A
    assert client.post(f"{B}/tasks/{c['id']}/dependencies", json={"depends_on_task_id": b["id"]}).status_code == 201  # C after B
    assert client.post(f"{B}/tasks/{b['id']}/dependencies", json={"depends_on_task_id": a["id"]}).json()["detail"]["code"] == "dependency_exists"
    assert client.post(f"{B}/tasks/{a['id']}/dependencies", json={"depends_on_task_id": a['id']}).json()["detail"]["code"] == "dependency_cycle"
    assert client.post(f"{B}/tasks/{a['id']}/dependencies", json={"depends_on_task_id": b["id"]}).json()["detail"]["code"] == "dependency_cycle"
    assert client.post(f"{B}/tasks/{a['id']}/dependencies", json={"depends_on_task_id": c["id"]}).json()["detail"]["code"] == "dependency_cycle"  # indirect
    blocked = client.post(f"{B}/tasks/{c['id']}/status", json={"status": "In Progress"})
    assert blocked.status_code == 409 and blocked.json()["detail"] == {"code": "dependencies_incomplete", "blocked_by": ["B"]}
    client.post(f"{B}/tasks/{a['id']}/status", json={"status": "Completed"})
    client.post(f"{B}/tasks/{b['id']}/status", json={"status": "Completed"})
    assert client.post(f"{B}/tasks/{c['id']}/status", json={"status": "In Progress"}).status_code == 200
    assert client.delete(f"{B}/tasks/{c['id']}/dependencies/{b['id']}").json()["depends_on"] == []
    assert client.delete(f"{B}/tasks/{c['id']}/dependencies/{b['id']}").status_code == 404
    other = client.post(f"{B}/projects/{proj['id']}/tasks", json={"code": "X", "title": "TEST DATA x"}).json()
    assert client.post(f"{B}/tasks/{other['id']}/dependencies", json={"depends_on_task_id": "nope"}).status_code == 404


def test_dependency_across_projects_is_refused(client, proj):
    pm(client)
    a = new_task(client, proj, "A")
    # second project on the same engagement
    p2 = client.post(f"{B}/projects", json={"code": "PRJ-T2", "name": "TEST DATA second", "engagement_id": proj["engagement_id"]}).json()
    other = new_task(client, p2, "A")
    assert client.post(f"{B}/tasks/{a['id']}/dependencies", json={"depends_on_task_id": other["id"]}).json()["detail"]["code"] == "dependency_other_project"


def test_comments_and_attachments_on_tasks(client, proj):
    pm(client)
    t = new_task(client, proj, "T1", assignee_subject="dev1")
    assert client.post(f"{B}/tasks/{t['id']}/comments", json={"body": ""}).status_code == 422
    assert client.post(f"{B}/tasks/{t['id']}/comments", json={"body": "TEST DATA first comment"}).status_code == 201
    act(client, "dev1", TASK_PERMS)
    client.post(f"{B}/tasks/{t['id']}/comments", json={"body": "TEST DATA reply"})
    assert [(c["author_subject"], c["body"]) for c in client.get(f"{B}/tasks/{t['id']}/comments").json()] == [("pm", "TEST DATA first comment"), ("dev1", "TEST DATA reply")]
    att = client.post(f"{B}/tasks/{t['id']}/attachments", json={"file_name": "design.png", "storage_reference": "private-object://t/design.png"})
    assert att.status_code == 201
    assert client.post(f"{B}/tasks/{t['id']}/attachments", json={"file_name": "x", "storage_reference": "https://h/x?token=1"}).status_code == 422
    assert len(client.get(f"{B}/tasks/{t['id']}/attachments").json()) == 1
    assert client.delete(f"{B}/tasks/{t['id']}/attachments/{att.json()['id']}").status_code == 200
    assert client.delete(f"{B}/tasks/{t['id']}/attachments/{att.json()['id']}").status_code == 404
    kinds = [a["action"] for a in client.get(f"{B}/tasks/{t['id']}/activity").json()]
    assert sorted(kinds) == ["task.attachment_added", "task.attachment_removed", "task.commented", "task.commented", "task.created"]


def test_assignment_notifies_the_assignee_when_a_template_exists(client, proj, db):
    pm(client)
    tpl = client.post("/api/v1/notifications/templates", json={"code": "task.assigned", "channel": "email", "subject_template": "Task {{task_code}} assigned",
                                                              "body_template": "You were assigned {{task_title}} in {{project_code}}, due {{due_date}}.",
                                                              "allowed_variables": ["task_code", "task_title", "project_code", "due_date"]})
    assert tpl.status_code in (200, 201), tpl.text
    t = new_task(client, proj, "N1", assignee_subject="dev1", due_date=NEXT_WEEK)
    new_task(client, proj, "N2", assignee_subject="pm")  # self-assignment sends nothing
    client.patch(f"{B}/tasks/{t['id']}", json={"assignee_subject": "dev2"})
    msgs = db.scalars(select(NotificationMessage).where(NotificationMessage.template_code == "task.assigned")).all()
    assert sorted(m.recipient_subject for m in msgs) == ["dev1", "dev2"] and "N1" in msgs[0].subject_text


# ---- dashboard and utilization ----------------------------------------------------------------------------------------------

def test_dashboard_reports_progress_workload_overdue_and_pending_approvals(client, proj):
    pm(client)
    new_task(client, proj, "A", assignee_subject="dev1", due_date=YESTERDAY, estimated_hours="4")
    new_task(client, proj, "B", assignee_subject="dev1", estimated_hours="6")
    done = new_task(client, proj, "C", assignee_subject="dev2")
    client.post(f"{B}/tasks/{done['id']}/status", json={"status": "Completed"})
    new_task(client, proj, "D")
    approved_time(client, "PRJ-T", [("3", True, "PRJ-T")])
    act(client, "consultant2", TASK_PERMS)
    ts = client.post("/api/v1/workforce-finance/timesheets", json={"period_start": D, "period_end": D, "entries": [{"work_date": D, "project_reference": "PRJ-T", "task_reference": "A", "description": "work", "hours": "2", "billable": True}]}).json()
    client.post(f"/api/v1/workforce-finance/timesheets/{ts['id']}/submit", json={"reason": "submitting", "expected_version": ts["version"]})
    pm(client)
    d = client.get(f"{B}/dashboard").json()
    assert d["task_status"] == {"Pending": 3, "In Progress": 0, "Completed": 1, "Cancelled": 0, "Overdue": 1}
    assert [t["code"] for t in d["overdue_tasks"]] == ["A"] and d["overdue_tasks"][0]["days_overdue"] == 1
    w = {x["assignee_subject"]: x for x in d["workload"]}
    assert w["dev1"] == {"assignee_subject": "dev1", "open_tasks": 2, "overdue_tasks": 1, "estimated_hours": "10.00"} and w["(unassigned)"]["open_tasks"] == 1
    assert d["projects"][0]["progress_pct"] == 25.0
    assert d["pending_approvals"] == {"billing_runs": 0, "timesheets": 1}  # the expense section is omitted: no expense review permission
    act(client, "worker", {"delivery:project:read", "delivery:task:read"})
    assert client.get(f"{B}/dashboard").json()["pending_approvals"] == {}


def test_utilization_report_and_its_guards(client, proj):
    approved_time(client, "PRJ-T", [("6", True, "PRJ-T"), ("2", False, "PRJ-T"), ("1", True, "OTHER")])
    pm(client)
    r = client.get(f"{B}/reports/utilization", params={"period_start": D, "period_end": D}).json()
    assert r["people"] == [{"employee_subject": "consultant", "approved_hours": "9.00", "billable_hours": "7.00", "billable_pct": "77.8", "utilization_pct": "112.5" if D0.weekday() < 5 else None}]
    assert {p["project_reference"]: p["approved_hours"] for p in r["projects"]} == {"OTHER": "1.00", "PRJ-T": "8.00"}
    assert client.get(f"{B}/reports/utilization", params={"period_start": NEXT_WEEK, "period_end": D}).status_code == 422
    assert client.get(f"{B}/reports/utilization", params={"period_start": D, "period_end": D, "daily_hours": 0}).status_code == 422
    assert client.get(f"{B}/reports/utilization", params={"period_start": "2020-01-01", "period_end": D}).status_code == 422  # over a year
    act(client, "nobody", {"delivery:project:read"})
    assert client.get(f"{B}/reports/utilization", params={"period_start": D, "period_end": D}).status_code == 403


# ---- authorization ----------------------------------------------------------------------------------------------------------

def test_role_permission_denials(client, proj):
    pm(client)
    t = new_task(client, proj, "T1")
    cases = [
        ("create task", "post", f"{B}/projects/{proj['id']}/tasks", {"code": "X1", "title": "TEST DATA x"}, "delivery:task:write"),
        ("update task", "patch", f"{B}/tasks/{t['id']}", {"title": "TEST DATA y"}, "delivery:task:write"),
        ("status", "post", f"{B}/tasks/{t['id']}/status", {"status": "In Progress"}, "delivery:task:write"),
        ("comment", "post", f"{B}/tasks/{t['id']}/comments", {"body": "x"}, "delivery:task:write"),
        ("dependency", "post", f"{B}/tasks/{t['id']}/dependencies", {"depends_on_task_id": t["id"]}, "delivery:task:write"),
        ("read task", "get", f"{B}/tasks/{t['id']}", None, "delivery:task:read"),
        ("list tasks", "get", f"{B}/tasks", None, "delivery:task:read"),
        ("activity", "get", f"{B}/tasks/{t['id']}/activity", None, "delivery:task:read"),
        ("edit project", "patch", f"{B}/projects/{proj['id']}", {"name": "TEST DATA z"}, "delivery:project:write"),
        ("add member", "post", f"{B}/projects/{proj['id']}/members", {"subject": "x"}, "delivery:project:write"),
        ("archive", "post", f"{B}/projects/{proj['id']}/archive", {"archived": True, "reason": "because"}, "delivery:project:manage"),
        ("overview", "get", f"{B}/projects/{proj['id']}/overview", None, "delivery:project:read"),
        ("dashboard", "get", f"{B}/dashboard", None, "delivery:project:read"),
    ]
    for label, method, url, body, needed in cases:
        act(client, "limited", TASK_PERMS - {needed})
        r = getattr(client, method)(url, **({"json": body} if body is not None else {}))
        assert r.status_code == 403, (label, r.status_code)
        act(client, "limited", set())
        assert getattr(client, method)(url, **({"json": body} if body is not None else {})).status_code == 403, label


def test_tasks_are_isolated_between_organizations(client, proj):
    pm(client)
    t = new_task(client, proj, "T1")
    act(client, "outsider", TASK_PERMS, org="org-b")
    assert client.get(f"{B}/tasks/{t['id']}").status_code == 404
    assert client.get(f"{B}/tasks").json() == []
    assert client.post(f"{B}/tasks/{t['id']}/comments", json={"body": "x"}).status_code == 404
    assert client.post(f"{B}/projects/{proj['id']}/tasks", json={"code": "Z", "title": "TEST DATA z"}).status_code == 404
    assert client.get(f"{B}/dashboard").json()["projects"] == []


def test_data_scope_limits_tasks_to_scoped_projects(client, db):
    import importlib.util
    from pathlib import Path
    path = Path(__file__).resolve().parents[1] / "scripts" / "seed_identity_fixtures.py"
    spec = importlib.util.spec_from_file_location("seed_identity_fixtures", path)
    seed = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(seed)
    data = seed.seed_fixtures(db, "org-a")
    perms = frozenset(seed.FIXTURE_PERMISSIONS)
    eng1, eng2 = data["engagements"]["FX-ENG-1"], data["engagements"]["FX-ENG-2"]
    client.app.dependency_overrides[get_principal] = lambda: Principal("fx-org-admin", "org-a", perms)
    projects = {}
    for n, eng in (("1", eng1), ("2", eng2)):
        r = client.post(f"{B}/projects", json={"code": f"SC-{n}", "name": f"TEST DATA scoped {n}", "engagement_id": eng})
        assert r.status_code == 201, r.text
        projects[n] = r.json()
        assert client.post(f"{B}/projects/{projects[n]['id']}/tasks", json={"code": f"T-{n}", "title": f"TEST DATA scoped task {n}"}).status_code == 201
    client.app.dependency_overrides[get_principal] = lambda: Principal("fx-project-lead", "org-a", perms)  # scoped to the project of FX-ENG-1
    visible = client.get(f"{B}/tasks").json()
    assert [t["code"] for t in visible] == ["T-1"]
    other = db.scalar(select(__import__("asaa_delivery.models", fromlist=["Task"]).Task.id).where(__import__("asaa_delivery.models", fromlist=["Task"]).Task.code == "T-2"))
    assert client.get(f"{B}/tasks/{other}").status_code == 404
    assert client.post(f"{B}/tasks/{other}/comments", json={"body": "x"}).status_code == 404
    assert client.post(f"{B}/projects/{projects['2']['id']}/tasks", json={"code": "ZZ", "title": "TEST DATA zz"}).status_code == 404
    assert [p["code"] for p in client.get(f"{B}/dashboard").json()["projects"]] == ["SC-1"]


# ---- end-to-end ------------------------------------------------------------------------------------------------------------

def test_end_to_end_project_tasks_time_approval_invoice(client, db):
    """Project -> tasks (assigned, dependency) -> time against the task -> timesheet approval -> billing run -> maker-checker review -> invoice issued."""
    pm(client, "pm")
    cust, eng, p = setup_project(client, code="PRJ-E2E", rate="150.00")
    pm(client, "pm")
    client.post(f"{B}/projects/{p['id']}/members", json={"subject": "consultant", "role": "Consultant"})
    design = new_task(client, p, "DESIGN", assignee_subject="consultant", estimated_hours="4", due_date=NEXT_WEEK)
    build = new_task(client, p, "BUILD", assignee_subject="consultant", estimated_hours="6", due_date=NEXT_WEEK)
    client.post(f"{B}/tasks/{build['id']}/dependencies", json={"depends_on_task_id": design["id"]})
    act(client, "consultant", TASK_PERMS)
    assert client.post(f"{B}/tasks/{build['id']}/status", json={"status": "In Progress"}).status_code == 409  # design first
    assert client.post(f"{B}/tasks/{design['id']}/status", json={"status": "In Progress"}).status_code == 200
    ts = client.post("/api/v1/workforce-finance/timesheets", json={"period_start": D, "period_end": D, "entries": [
        {"work_date": D, "project_reference": "PRJ-E2E", "task_reference": "DESIGN", "description": "design work", "hours": "4", "billable": True},
        {"work_date": D, "project_reference": "PRJ-E2E", "task_reference": "BUILD", "description": "build work", "hours": "2", "billable": True}]}).json()
    sub = client.post(f"/api/v1/workforce-finance/timesheets/{ts['id']}/submit", json={"reason": "weekly", "expected_version": ts["version"]}).json()
    assert client.get(f"{B}/tasks/{design['id']}").json()["actual_hours"] == "0.00"  # unapproved time does not count
    assert client.post(f"{B}/tasks/{design['id']}/status", json={"status": "Completed"}).status_code == 200
    act(client, "consultant", TASK_PERMS | {"tms:timesheet:review"})
    assert client.post(f"/api/v1/workforce-finance/timesheets/{ts['id']}/review", json={"decision": "approve", "reason": "self", "expected_version": sub["version"]}).status_code == 403
    act(client, "manager", TASK_PERMS)
    assert client.post(f"/api/v1/workforce-finance/timesheets/{ts['id']}/review", json={"decision": "approve", "reason": "checked", "expected_version": sub["version"]}).status_code == 200
    pm(client, "pm")
    assert client.get(f"{B}/tasks/{design['id']}").json()["actual_hours"] == "4.00"
    assert client.get(f"{B}/tasks/{build['id']}").json()["actual_hours"] == "2.00"
    ov = client.get(f"{B}/projects/{p['id']}/overview").json()
    assert ov["actual_hours"] == "6.00" and ov["estimated_hours"] == "10.00" and ov["progress_pct"] == 50.0
    run = client.post(f"{B}/projects/{p['id']}/billing-runs", json=run_body())
    assert run.status_code == 201, run.text
    run = run.json()
    assert float(run["hours"]) == 6 and float(run["amount"]) == 900
    act(client, "finance-lead", TASK_PERMS | {"ar:invoice:issue"})
    assert client.post(f"{B}/billing-runs/{run['id']}/review", json={"decision": "approve", "reason": "hours verified"}).json()["status"] == "Approved"
    issued = client.post(f"/api/v1/ar/invoices/{run['invoice_id']}/issue", json={"expected_version": client.get(f"/api/v1/ar/invoices/{run['invoice_id']}").json()["version"], "reason": "approved billing run"})
    assert issued.status_code == 200, issued.text
    inv = client.get(f"/api/v1/ar/invoices/{run['invoice_id']}").json()
    assert inv["status"] in {"Issued", "Open"} and float(inv["total"]) == 900
    actions = set(db.scalars(select(AuditEvent.action)).all())
    assert {"project.created", "task.created", "task.status_changed", "project.billing_run_created", "project.billing_run_reviewed"} <= actions


# ---- budgets ----------------------------------------------------------------------------------------------------------------

def test_project_budget_against_expenses_purchases_and_time(client, proj):
    PR = {"procurement:request:write", "procurement:request:read", "procurement:request:read:all", "procurement:request:submit", "procurement:request:review",
          "expense:claim:write", "expense:claim:read", "expense:claim:submit", "expense:claim:review", "expense:claim:reimburse"}
    pm(client)
    assert client.get(f"{B}/projects/{proj['id']}/budget").json()["budget_amount"] is None
    assert client.patch(f"{B}/projects/{proj['id']}", json={"budget_amount": "-5"}).status_code == 422
    assert client.patch(f"{B}/projects/{proj['id']}", json={"budget_amount": "2000.00"}).json()["budget_amount"] == "2000.00"
    approved_time(client, "PRJ-T", [("4", True, "PRJ-T")])  # at the 100.00 project rate = 400
    act(client, "buyer", TASK_PERMS | PR)
    claims = []
    for amount, cur in (("250.00", "INR"), ("99.00", "USD")):
        c = client.post("/api/v1/workforce-finance/expenses", json={"expense_date": D, "category_code": "TRAVEL", "description": "TEST DATA travel", "amount": amount, "currency": cur, "project_reference": "PRJ-T"}).json()
        s = client.post(f"/api/v1/workforce-finance/expenses/{c['id']}/submit", json={"reason": "complete", "expected_version": c["version"]}).json()
        claims.append((c["id"], s["version"]))
    pr = client.post("/api/v1/ap/purchase-requests", json={"title": "TEST DATA kit", "purpose": "project hardware", "needed_by": NEXT_WEEK, "currency": "INR", "project_reference": "PRJ-T",
                                                          "lines": [{"description": "dock", "quantity": "2", "unit_of_measure": "each", "estimated_unit_cost": "500.00"}]}).json()
    prs = client.post(f"/api/v1/ap/purchase-requests/{pr['id']}/submit", json={"expected_version": pr["version"], "reason": "ready"}).json()
    act(client, "approver", TASK_PERMS | PR)
    for cid, ver in claims:
        assert client.post(f"/api/v1/workforce-finance/expenses/{cid}/review", json={"decision": "approve", "reason": "approved", "expected_version": ver}).status_code == 200
    assert client.post(f"/api/v1/ap/purchase-requests/{pr['id']}/review", json={"expected_version": prs["version"], "decision": "approve", "reason": "needed"}).status_code == 200
    pm(client)
    b = client.get(f"{B}/projects/{proj['id']}/budget").json()
    assert b["lines"] == {"expenses": "250.00", "purchase_requests": "1000.00", "time_at_project_rate": "400.00"}
    assert b["total_spend"] == "1650.00" and b["remaining"] == "350.00" and b["spend_pct"] == "82.5" and b["over_budget"] is False and b["other_currency_items_not_converted"] == 1
    client.patch(f"{B}/projects/{proj['id']}", json={"budget_amount": "1500.00"})
    assert client.get(f"{B}/projects/{proj['id']}/budget").json()["over_budget"] is True
    act(client, "pm-no-time", TASK_PERMS - {"tms:timesheet:read:all"})
    assert "time_at_project_rate" not in client.get(f"{B}/projects/{proj['id']}/budget").json()["lines"]  # time cost needs timesheet read-all
    act(client, "nobody", set())
    assert client.get(f"{B}/projects/{proj['id']}/budget").status_code == 403
