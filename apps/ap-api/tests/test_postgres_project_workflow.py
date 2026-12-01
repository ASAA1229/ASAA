"""Project -> tasks -> time -> approval -> invoice on real PostgreSQL (row locks, constraints, defaults). Needs ASAA_AP_POSTGRES_TEST_URL and a migrated
database, exactly like test_postgres_integration. All data is TEMPORARY / TEST DATA in a unique organization."""
import os
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from asaa_ap.database import SessionLocal, get_db
from asaa_ap.main import app
from asaa_ap.security import Principal, get_principal
from test_projects_billing import D, run_body

POSTGRES_URL = os.getenv("ASAA_AP_POSTGRES_TEST_URL")
ORG = f"pg-project-org-{uuid4().hex[:10]}"
pytestmark = pytest.mark.skipif(not POSTGRES_URL, reason="requires ASAA_AP_POSTGRES_TEST_URL")
PERMS = frozenset({"delivery:engagement:read", "delivery:engagement:write", "delivery:engagement:manage", "ar:customer:write", "ar:customer:read", "ar:invoice:read", "ar:invoice:write",
                   "ar:invoice:issue", "tms:timesheet:read:all", "tms:timesheet:write", "tms:timesheet:read", "tms:timesheet:submit", "tms:timesheet:review",
                   "delivery:project:read", "delivery:project:write", "delivery:project:manage", "delivery:project:bill", "delivery:project:bill:approve",
                   "delivery:task:read", "delivery:task:write"})


@pytest.fixture(scope="module")
def pg():
    if os.getenv("ASAA_AP_DATABASE_URL") != POSTGRES_URL:
        pytest.fail("API engine and PostgreSQL test URL must target the same database")

    def override_db():
        session = SessionLocal()
        try:
            yield session
        finally:
            session.close()

    app.dependency_overrides[get_db] = override_db
    with TestClient(app) as client:
        yield client
    app.dependency_overrides.clear()


def as_(client, subject):
    app.dependency_overrides[get_principal] = lambda: Principal(subject, ORG, PERMS)


def test_workflow_on_postgresql(pg):
    B = "/api/v1/delivery"
    as_(pg, "pm")
    cust = pg.post("/api/v1/ar/customers", json={"legal_name": "TEST DATA Client", "email": "c@example.test", "customer_code": "PG-C"}).json()
    eng = pg.post(f"{B}/engagements", json={"code": "ENG-PG", "title": "TEST DATA engagement", "customer_id": cust["id"], "start_date": D, "currency": "INR"}).json()
    as_(pg, "pm2")
    assert pg.post(f"{B}/engagements/{eng['id']}/status", json={"status": "Active", "reason": "go live"}).status_code == 200
    as_(pg, "pm")
    p = pg.post(f"{B}/projects", json={"code": "PRJ-PG", "name": "TEST DATA project", "engagement_id": eng["id"], "hourly_rate": "100.00", "priority": "High", "due_date": D}).json()
    as_(pg, "pm2")
    assert pg.post(f"{B}/projects/{p['id']}/status", json={"status": "Active", "reason": "approved"}).status_code == 200
    as_(pg, "pm")
    assert pg.post(f"{B}/projects/{p['id']}/members", json={"subject": "consultant"}).status_code == 201
    a = pg.post(f"{B}/projects/{p['id']}/tasks", json={"code": "A", "title": "TEST DATA a", "assignee_subject": "consultant", "estimated_hours": "3"}).json()
    b = pg.post(f"{B}/projects/{p['id']}/tasks", json={"code": "B", "title": "TEST DATA b", "due_date": "2000-01-01"}).json()
    assert pg.post(f"{B}/tasks/{b['id']}/dependencies", json={"depends_on_task_id": a["id"]}).status_code == 201
    assert pg.post(f"{B}/tasks/{a['id']}/dependencies", json={"depends_on_task_id": b["id"]}).json()["detail"]["code"] == "dependency_cycle"
    assert [t["code"] for t in pg.get(f"{B}/tasks?status=Overdue").json()] == ["B"]
    assert pg.post(f"{B}/tasks/{a['id']}/comments", json={"body": "TEST DATA note"}).status_code == 201
    as_(pg, "consultant")
    ts = pg.post("/api/v1/workforce-finance/timesheets", json={"period_start": D, "period_end": D, "entries": [
        {"work_date": D, "project_reference": "PRJ-PG", "task_reference": "A", "description": "work", "hours": "3", "billable": True}]}).json()
    sub = pg.post(f"/api/v1/workforce-finance/timesheets/{ts['id']}/submit", json={"reason": "weekly", "expected_version": ts["version"]}).json()
    as_(pg, "manager")
    assert pg.post(f"/api/v1/workforce-finance/timesheets/{ts['id']}/review", json={"decision": "approve", "reason": "checked", "expected_version": sub["version"]}).status_code == 200
    as_(pg, "pm")
    assert pg.get(f"{B}/tasks/{a['id']}").json()["actual_hours"] == "3.00"
    assert pg.get(f"{B}/dashboard").json()["task_status"]["Overdue"] == 1
    assert pg.get(f"{B}/reports/utilization", params={"period_start": D, "period_end": D}).json()["people"][0]["approved_hours"] == "3.00"
    run = pg.post(f"{B}/projects/{p['id']}/billing-runs", json=run_body()).json()
    assert float(run["amount"]) == 300
    as_(pg, "finance")
    assert pg.post(f"{B}/billing-runs/{run['id']}/review", json={"decision": "approve", "reason": "verified"}).json()["status"] == "Approved"
    inv = pg.get(f"/api/v1/ar/invoices/{run['invoice_id']}").json()
    assert pg.post(f"/api/v1/ar/invoices/{inv['id']}/issue", json={"expected_version": inv["version"], "reason": "billing run approved"}).status_code == 200
