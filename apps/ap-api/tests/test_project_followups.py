"""Follow-ups to tasks/project management: project rate edit, purchase-order commitments in the budget, utilization net of holidays and approved
leave, and scheduled deadline reminders. All data is TEMPORARY / TEST DATA."""
import contextlib
import importlib.util
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy import select

from asaa_ap.models import AuditEvent
from asaa_attendance.models import Holiday
from asaa_delivery.models import Milestone
from asaa_identity.models import IdentitySubjectLink
from asaa_notifications.models import NotificationMessage
from asaa_people.models import Employee, LeaveRequest
from asaa_governance.administration import OrganizationProfile
from test_projects_billing import act, approved_time, run_body
from test_tasks_project_management import B, NEXT_WEEK, TASK_PERMS, db, new_task, pm, proj  # noqa: F401  (fixtures)

PROC = {"procurement:request:write", "procurement:request:read", "procurement:request:read:all", "procurement:request:submit", "procurement:request:review",
        "supplier:read", "supplier:write", "supplier:status", "supplier:verify", "ap:po:write", "ap:po:read", "ap:po:review", "ap:po:issue", "ap:po:cancel"}


# ---- project rate --------------------------------------------------------------------------------------------------------------

def test_rate_edit_needs_manage_is_audited_and_changes_billing(client, proj, db):
    act(client, "writer", TASK_PERMS - {"delivery:project:manage"})
    assert client.patch(f"{B}/projects/{proj['id']}", json={"hourly_rate": "250.00"}).status_code == 403
    assert client.patch(f"{B}/projects/{proj['id']}", json={"name": "TEST DATA renamed"}).status_code == 200  # other edits still allowed
    pm(client)
    assert client.patch(f"{B}/projects/{proj['id']}", json={"hourly_rate": None}).status_code == 422
    assert client.patch(f"{B}/projects/{proj['id']}", json={"hourly_rate": "-1"}).status_code == 422
    r = client.patch(f"{B}/projects/{proj['id']}", json={"hourly_rate": "250.00"})
    assert r.status_code == 200 and r.json()["hourly_rate"] == "250.00"
    event = db.scalar(select(AuditEvent).where(AuditEvent.action == "project.rate_changed"))
    assert event.details == {"from": "100.00", "to": "250.00"} and event.actor_id == "pm"
    approved_time(client, "PRJ-T", [("2", True, "PRJ-T")])
    pm(client)
    run = client.post(f"{B}/projects/{proj['id']}/billing-runs", json=run_body()).json()
    assert float(run["amount"]) == 500  # priced at the new rate
    assert client.patch(f"{B}/projects/{proj['id']}", json={"hourly_rate": "300.00"}).json()["detail"]["code"] == "billing_runs_pending"


# ---- purchase-order commitments ------------------------------------------------------------------------------------------------

def test_approved_purchase_order_commits_against_the_budget(client, proj):
    pm(client)
    client.patch(f"{B}/projects/{proj['id']}", json={"budget_amount": "5000.00"})
    act(client, "buyer", TASK_PERMS | PROC)
    pr = client.post("/api/v1/ap/purchase-requests", json={"title": "TEST DATA kit", "purpose": "hardware", "needed_by": NEXT_WEEK, "currency": "INR", "project_reference": "PRJ-T",
                                                          "lines": [{"description": "dock", "quantity": "2", "unit_of_measure": "each", "estimated_unit_cost": "500.00"}]}).json()
    sub = client.post(f"/api/v1/ap/purchase-requests/{pr['id']}/submit", json={"expected_version": pr["version"], "reason": "ready"}).json()
    act(client, "approver", TASK_PERMS | PROC)
    assert client.post(f"/api/v1/ap/purchase-requests/{pr['id']}/review", json={"expected_version": sub["version"], "decision": "approve", "reason": "needed"}).status_code == 200
    pm(client)
    b = client.get(f"{B}/projects/{proj['id']}/budget").json()
    assert b["lines"]["purchase_requests"] == "1000.00" and b["committed"] == "1000.00" and b["actual"] == "0.00"
    act(client, "buyer", TASK_PERMS | PROC)
    sup = client.post("/api/v1/ap/suppliers", json={"legal_name": "TEST DATA Supplier", "email": "s@example.test", "category": "Goods"}).json()
    client.post(f"/api/v1/ap/suppliers/{sup['id']}/status", json={"expected_version": 1, "status": "Pending Verification", "reason": "docs in"})
    assert client.post(f"/api/v1/ap/suppliers/{sup['id']}/status", json={"expected_version": 2, "status": "Active", "reason": "verified ok"}).status_code == 200
    po = client.post("/api/v1/ap/purchase-orders", json={"supplier_id": sup["id"], "currency": "INR", "purchase_request_id": pr["id"],
                                                         "lines": [{"description": "dock", "quantity": "2", "unit_of_measure": "each", "unit_price": "420.00"}]}).json()
    pm(client)
    assert client.get(f"{B}/projects/{proj['id']}/budget").json()["lines"]["purchase_orders"] == "0.00"  # a draft order commits nothing yet
    act(client, "po-approver", TASK_PERMS | PROC)
    assert client.post(f"/api/v1/ap/purchase-orders/{po['id']}/review", json={"decision": "approve", "reason": "approved ok"}).status_code == 200
    pm(client)
    b = client.get(f"{B}/projects/{proj['id']}/budget").json()
    # the order supersedes its request: 840 committed, not 840 + 1000
    assert b["lines"]["purchase_orders"] == "840.00" and b["lines"]["purchase_requests"] == "0.00" and b["committed"] == "840.00"
    assert b["total_spend"] == "840.00" and b["remaining"] == "4160.00"
    act(client, "buyer", TASK_PERMS | PROC)
    cancel = client.post(f"/api/v1/ap/purchase-orders/{po['id']}/cancel", json={"reason": "supplier withdrew"})
    assert cancel.status_code == 200, cancel.text
    pm(client)
    b = client.get(f"{B}/projects/{proj['id']}/budget").json()  # a cancelled order releases its commitment; the approved request counts again
    assert b["lines"]["purchase_orders"] == "0.00" and b["lines"]["purchase_requests"] == "1000.00"


# ---- utilization net of holidays and leave -------------------------------------------------------------------------------------

def test_utilization_capacity_nets_holidays_and_approved_leave(client, proj, db):
    emp = Employee(organization_id="org-a", first_name="TEST", last_name="DATA", employment_type="Full-time", created_by="seed")
    db.add(emp)
    db.flush()
    db.add(IdentitySubjectLink(organization_id="org-a", employee_id=emp.id, subject="consultant", created_by="seed"))
    leave = dict(organization_id="org-a", employee_id=emp.id, leave_category="annual", created_by="seed")
    db.add_all([Holiday(organization_id="org-a", holiday_date=date(2026, 11, 5), name="TEST DATA holiday", optional=False, created_by="seed"),
                Holiday(organization_id="org-a", holiday_date=date(2026, 11, 6), name="TEST DATA optional", optional=True, created_by="seed"),
                Holiday(organization_id="org-a", holiday_date=date(2026, 11, 7), name="TEST DATA saturday", optional=False, created_by="seed"),
                LeaveRequest(start_date=date(2026, 11, 3), end_date=date(2026, 11, 4), status="Approved", **leave),
                LeaveRequest(start_date=date(2026, 11, 3), end_date=date(2026, 11, 3), status="Approved", **leave),  # overlaps: counted once
                LeaveRequest(start_date=date(2026, 11, 6), end_date=date(2026, 11, 6), status="Submitted", **leave),
                LeaveRequest(start_date=date(2026, 11, 2), end_date=date(2026, 11, 2), status="Rejected", **leave)])
    db.commit()
    for who in ("consultant", "contractor"):
        act(client, who, TASK_PERMS)
        ts = client.post("/api/v1/workforce-finance/timesheets", json={"period_start": "2026-11-02", "period_end": "2026-11-06", "entries": [
            {"work_date": "2026-11-02", "project_reference": "PRJ-T", "task_reference": "x", "description": "work", "hours": "8", "billable": True}]}).json()
        sub = client.post(f"/api/v1/workforce-finance/timesheets/{ts['id']}/submit", json={"reason": "weekly", "expected_version": ts["version"]}).json()
        act(client, "manager", TASK_PERMS)
        assert client.post(f"/api/v1/workforce-finance/timesheets/{ts['id']}/review", json={"decision": "approve", "reason": "checked", "expected_version": sub["version"]}).status_code == 200
    pm(client)
    r = client.get(f"{B}/reports/utilization", params={"period_start": "2026-11-02", "period_end": "2026-11-06"}).json()
    assert r["weekdays"] == 5 and r["holiday_days"] == 1 and r["capacity_hours_per_person"] == "32"
    people = {p["employee_subject"]: p for p in r["people"]}
    c, o = people["consultant"], people["contractor"]
    assert (c["leave_days"], c["available_days"], c["capacity_hours"], c["utilization_pct"]) == (2, 2, "16", "50.0")
    assert (o["leave_days"], o["available_days"], o["capacity_hours"], o["utilization_pct"]) == (0, 4, "32", "25.0")  # no linked employee: no leave netting


# ---- deadline reminders --------------------------------------------------------------------------------------------------------

KINDS = ("task.due_soon", "task.overdue", "milestone.due_soon", "milestone.overdue")


def make_templates(client):
    for k in KINDS:
        r = client.post("/api/v1/notifications/templates", json={"code": k, "channel": "email", "subject_template": k + " {{item_code}}", "body_template": "{{item_title}} in {{project_code}} due {{due_date}} ({{days}} days)",
                                                                  "allowed_variables": ["item_code", "item_title", "project_code", "due_date", "days"]})
        assert r.status_code == 201, r.text


def seed_work(client, proj):
    pm(client)
    today = datetime.now(timezone.utc).date()
    yesterday = (today - timedelta(days=1)).isoformat()
    soon = (today + timedelta(days=2)).isoformat()
    new_task(client, proj, "SOON", assignee_subject="dev1", due_date=soon)
    new_task(client, proj, "LATE", assignee_subject="dev2", due_date=yesterday)
    new_task(client, proj, "FAR", assignee_subject="dev1", due_date=(today + timedelta(days=30)).isoformat())
    new_task(client, proj, "NOBODY", due_date=yesterday)  # no assignee: nobody to remind
    done = new_task(client, proj, "DONE", assignee_subject="dev1", due_date=yesterday)
    client.post(f"{B}/tasks/{done['id']}/status", json={"status": "Completed"})
    client.post(f"{B}/engagements/{proj['engagement_id']}/milestones", json={"title": "TEST DATA ms soon", "due_date": soon})
    client.post(f"{B}/engagements/{proj['engagement_id']}/milestones", json={"title": "TEST DATA ms late", "due_date": yesterday})


def set_organization_timezone(db, organization_id="org-a", timezone_name="UTC"):
    profile = db.scalar(select(OrganizationProfile).where(OrganizationProfile.organization_id == organization_id))
    if profile is None:
        profile = OrganizationProfile(
            organization_id=organization_id,
            display_name="TEST DATA organization",
            updated_by="tester",
        )
        db.add(profile)
    profile.timezone = timezone_name
    db.commit()


def messages(db):
    return sorted((m.template_code, m.recipient_subject) for m in db.scalars(select(NotificationMessage)).all())


def test_reminders_queue_due_soon_and_overdue_once_per_item_per_day(client, proj, db):
    set_organization_timezone(db)
    pm(client)
    make_templates(client)
    seed_work(client, proj)
    first = client.post(f"{B}/reminders/run").json()
    assert first["queued"] == {"task.due_soon": 1, "task.overdue": 1, "milestone.due_soon": 1, "milestone.overdue": 1, "already_queued": 0} and first["total"] == 4
    assert messages(db) == [("milestone.due_soon", "pm"), ("milestone.overdue", "pm"), ("task.due_soon", "dev1"), ("task.overdue", "dev2")]
    again = client.post(f"{B}/reminders/run").json()  # idempotent
    assert again["total"] == 0 and again["queued"]["already_queued"] == 4 and len(messages(db)) == 4
    wide = client.post(f"{B}/reminders/run?lead_days=60").json()  # configurable window: FAR is now inside it
    assert wide["queued"]["task.due_soon"] == 1 and wide["total"] == 1
    assert len(messages(db)) == 5


def test_reminders_respect_lead_days_and_the_overdue_switch(client, proj, db):
    set_organization_timezone(db)
    pm(client)
    make_templates(client)
    seed_work(client, proj)
    r = client.post(f"{B}/reminders/run?lead_days=1&include_overdue=false").json()
    assert r["total"] == 0 and r["overdue_included"] is False and r["lead_days"] == 1  # the due-soon items are 2 days out
    r = client.post(f"{B}/reminders/run?lead_days=2&include_overdue=false").json()
    assert r["queued"]["task.due_soon"] == 1 and r["queued"]["milestone.due_soon"] == 1 and r["queued"]["task.overdue"] == 0 and r["total"] == 2
    assert client.post(f"{B}/reminders/run?lead_days=999").status_code == 422


def test_reminders_do_nothing_without_templates_and_skip_closed_work(client, proj, db):
    set_organization_timezone(db)
    pm(client)
    seed_work(client, proj)
    assert client.post(f"{B}/reminders/run").json()["total"] == 0 and messages(db) == []
    make_templates(client)
    tasks = {t["code"]: t for t in client.get(f"{B}/tasks").json()}
    client.post(f"{B}/tasks/{tasks['LATE']['id']}/status", json={"status": "Cancelled", "reason": "dropped"})
    assert client.post(f"{B}/reminders/run").json()["queued"]["task.overdue"] == 0  # cancelled work is not chased
    for m in db.scalars(select(Milestone)).all():
        m.status = "Accepted"
    db.commit()
    assert client.post(f"{B}/reminders/run").json()["queued"]["milestone.due_soon"] == 0


def test_reminder_run_needs_manage_and_is_audited(client, proj, db):
    set_organization_timezone(db)
    act(client, "writer", TASK_PERMS - {"delivery:project:manage"})
    assert client.post(f"{B}/reminders/run").status_code == 403
    pm(client)
    assert client.post(f"{B}/reminders/run").status_code == 200
    assert db.scalar(select(AuditEvent.id).where(AuditEvent.action == "project.reminders_run")) is not None


def test_reminders_are_isolated_per_organization(client, proj, db):
    set_organization_timezone(db)
    set_organization_timezone(db, "org-b")
    pm(client)
    make_templates(client)
    seed_work(client, proj)
    act(client, "other", TASK_PERMS, org="org-b")
    assert client.post(f"{B}/reminders/run").json()["total"] == 0
    assert messages(db) == []


def test_reminders_require_an_organization_timezone(client, proj):
    pm(client)
    response = client.post(f"{B}/reminders/run")
    assert response.status_code == 409
    assert response.json()["detail"]["policy"] == "organization_timezone"


def test_reminder_script_runs_for_every_organization(client, proj, db, monkeypatch, capsys):
    set_organization_timezone(db)
    pm(client)
    make_templates(client)
    seed_work(client, proj)
    path = Path(__file__).resolve().parents[1] / "scripts" / "send_deadline_reminders.py"
    spec = importlib.util.spec_from_file_location("send_deadline_reminders", path)
    script = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(script)

    class Engine:
        def dispose(self):
            pass

    from asaa_ap import database
    monkeypatch.setattr(database, "build_session_factory", lambda url=None: (Engine(), lambda: contextlib.nullcontext(db)))
    assert script.main([]) == 0
    assert "'total': 4" in capsys.readouterr().out
    assert script.main(["--no-overdue", "--lead-days", "5"]) == 0
    assert "'total': 0" in capsys.readouterr().out  # already queued today
    assert len(messages(db)) == 4
    assert script.main(["--database-url", "postgresql://u:secret@h/db"]) == 2  # a password in the URL is refused


def test_reminder_script_skips_only_organizations_without_a_timezone(
    client, proj, db, monkeypatch, capsys
):
    set_organization_timezone(db)
    path = Path(__file__).resolve().parents[1] / "scripts" / "send_deadline_reminders.py"
    spec = importlib.util.spec_from_file_location("send_deadline_reminders_without_timezone", path)
    script = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(script)

    class Engine:
        def dispose(self):
            pass

    from asaa_ap import database
    from asaa_delivery import reminders
    monkeypatch.setattr(
        database, "build_session_factory", lambda url=None: (Engine(), lambda: contextlib.nullcontext(db))
    )
    monkeypatch.setattr(reminders, "organizations_with_deadlines", lambda _db: ["org-a", "org-b"])
    assert script.main([]) == 0
    assert "organization_timezone_not_configured" in capsys.readouterr().out
