"""Project entity and time-to-invoice generation with maker-checker approval. All data is TEMPORARY / TEST DATA."""
from datetime import date, timedelta

from asaa_ap.security import Principal, get_principal

PERMS = {"delivery:engagement:read", "delivery:engagement:write", "delivery:engagement:manage", "ar:customer:write", "ar:customer:read",
         "ar:invoice:read", "ar:invoice:write", "tms:timesheet:read:all", "tms:timesheet:write", "tms:timesheet:read", "tms:timesheet:submit",
         "tms:timesheet:review", "delivery:project:read", "delivery:project:write", "delivery:project:manage", "delivery:project:bill",
         "delivery:project:bill:approve"}
D = date.today().isoformat()


def act(client, subject, perms=PERMS, org="org-a"):
    client.app.dependency_overrides[get_principal] = lambda: Principal(subject, org, frozenset(perms))


def setup_project(client, code="PRJ-TD", rate="100.00"):
    act(client, "pm")
    cust = client.post("/api/v1/ar/customers", json={"legal_name": "TEST DATA Client", "email": "c@example.test", "customer_code": "TD-C"}).json()
    eng = client.post("/api/v1/delivery/engagements", json={"code": "ENG-TD", "title": "TEST DATA engagement", "customer_id": cust["id"], "start_date": D, "currency": "INR"}).json()
    act(client, "pm2")
    assert client.post(f"/api/v1/delivery/engagements/{eng['id']}/status", json={"status": "Active", "reason": "go live"}).status_code == 200
    act(client, "pm")
    p = client.post("/api/v1/delivery/projects", json={"code": code, "name": "TEST DATA project", "engagement_id": eng["id"], "hourly_rate": rate})
    assert p.status_code == 201, p.text
    p = p.json()
    assert client.post(f"/api/v1/delivery/projects/{p['id']}/status", json={"status": "Active", "reason": "not me"}).status_code == 403  # maker cannot activate
    act(client, "pm2")
    assert client.post(f"/api/v1/delivery/projects/{p['id']}/status", json={"status": "Active", "reason": "approved start"}).status_code == 200
    return cust, eng, p


def approved_time(client, code, entries):
    """entries: list of (hours, billable, project_reference). Returns after the timesheet is Approved by a different person."""
    act(client, "consultant")
    ts = client.post("/api/v1/workforce-finance/timesheets", json={"period_start": D, "period_end": D, "entries": [
        {"work_date": D, "project_reference": ref, "task_reference": f"t{i}", "description": "work", "hours": h, "billable": b} for i, (h, b, ref) in enumerate(entries)]})
    assert ts.status_code == 201, ts.text
    ts = ts.json()
    sub = client.post(f"/api/v1/workforce-finance/timesheets/{ts['id']}/submit", json={"reason": "submitting", "expected_version": ts["version"]}).json()
    act(client, "manager")
    assert client.post(f"/api/v1/workforce-finance/timesheets/{ts['id']}/review", json={"decision": "approve", "reason": "looks right", "expected_version": sub["version"]}).status_code == 200


def run_body(**kw):
    return {"period_start": D, "period_end": D, "issue_date": D, "due_date": (date.today() + timedelta(days=30)).isoformat(), **kw}


def test_billing_run_creates_draft_invoice_with_maker_checker(client):
    cust, eng, p = setup_project(client)
    act(client, "consultant-draft")
    ts = client.post("/api/v1/workforce-finance/timesheets", json={"period_start": D, "period_end": D, "entries": [
        {"work_date": D, "project_reference": "PRJ-TD", "task_reference": "t", "description": "draft work", "hours": "9", "billable": True}]}).json()
    approved_time(client, "PRJ-TD", [("5", True, "PRJ-TD"), ("2", False, "PRJ-TD"), ("1", True, "OTHER")])
    act(client, "pm")
    un = client.get(f"/api/v1/delivery/projects/{p['id']}/unbilled-time").json()
    assert un["hours"] == "5.00" or float(un["hours"]) == 5  # draft timesheet, non-billable and other-project time are excluded
    assert float(un["amount"]) == 500
    run = client.post(f"/api/v1/delivery/projects/{p['id']}/billing-runs", json=run_body())
    assert run.status_code == 201, run.text
    run = run.json()
    assert run["status"] == "Pending Approval" and float(run["amount"]) == 500
    inv = client.get(f"/api/v1/ar/invoices/{run['invoice_id']}").json()
    assert inv["status"] == "Draft" and float(inv["total"]) == 500 and inv["customer_id"] == cust["id"] and inv["currency"] == "INR"
    assert float(client.get(f"/api/v1/delivery/projects/{p['id']}/unbilled-time").json()["hours"]) == 0
    assert client.post(f"/api/v1/delivery/projects/{p['id']}/billing-runs", json=run_body()).status_code == 409  # nothing left to bill
    assert client.post(f"/api/v1/delivery/billing-runs/{run['id']}/review", json={"decision": "approve", "reason": "self approval"}).status_code == 403
    act(client, "finance-lead")
    ok = client.post(f"/api/v1/delivery/billing-runs/{run['id']}/review", json={"decision": "approve", "reason": "hours verified"})
    assert ok.status_code == 200 and ok.json()["status"] == "Approved"
    assert client.post(f"/api/v1/delivery/billing-runs/{run['id']}/review", json={"decision": "approve", "reason": "twice"}).status_code == 409
    assert float(client.get(f"/api/v1/delivery/projects/{p['id']}").json()["billed_amount"]) == 500
    assert ts["id"]


def test_rejection_voids_draft_and_releases_time(client):
    _, _, p = setup_project(client)
    approved_time(client, "PRJ-TD", [("4", True, "PRJ-TD")])
    act(client, "pm")
    run = client.post(f"/api/v1/delivery/projects/{p['id']}/billing-runs", json=run_body()).json()
    act(client, "finance-lead")
    assert client.post(f"/api/v1/delivery/billing-runs/{run['id']}/review", json={"decision": "reject", "reason": "wrong rate"}).json()["status"] == "Rejected"
    assert client.get(f"/api/v1/ar/invoices/{run['invoice_id']}").json()["status"] == "Void"
    act(client, "pm")
    assert float(client.get(f"/api/v1/delivery/projects/{p['id']}/unbilled-time").json()["hours"]) == 4
    assert client.post(f"/api/v1/delivery/projects/{p['id']}/billing-runs", json=run_body()).status_code == 201


def test_guards_permissions_tenant_and_rules(client):
    _, eng, p = setup_project(client, rate="50.00")
    act(client, "pm")
    assert client.post("/api/v1/delivery/projects", json={"code": "PRJ-TD", "name": "dup project", "engagement_id": eng["id"]}).status_code == 409
    assert client.post("/api/v1/delivery/projects", json={"code": "PRJ-X", "name": "usd project", "engagement_id": eng["id"], "currency": "USD"}).status_code == 422
    norate = client.post("/api/v1/delivery/projects", json={"code": "PRJ-NR", "name": "no rate", "engagement_id": eng["id"]}).json()
    assert client.post(f"/api/v1/delivery/projects/{norate['id']}/billing-runs", json=run_body()).status_code == 409  # not active
    assert client.post(f"/api/v1/delivery/projects/{p['id']}/billing-runs", json=run_body()).status_code == 409  # no billable time
    act(client, "limited", {"delivery:project:bill", "delivery:project:read"})
    assert client.post(f"/api/v1/delivery/projects/{p['id']}/billing-runs", json=run_body()).status_code == 403  # needs ar:invoice:write
    act(client, "viewer", {"delivery:project:read"})
    assert client.get(f"/api/v1/delivery/projects/{p['id']}/unbilled-time").status_code == 403
    assert client.post(f"/api/v1/delivery/projects/{p['id']}/status", json={"status": "Closed", "reason": "nope"}).status_code == 403
    act(client, "other", PERMS, org="org-b")
    assert client.get(f"/api/v1/delivery/projects/{p['id']}").status_code == 404
    assert client.get("/api/v1/delivery/projects").json() == []
    act(client, "pm2")
    assert client.post(f"/api/v1/delivery/projects/{p['id']}/status", json={"status": "Closed", "reason": "work finished"}).status_code == 200
    assert client.post(f"/api/v1/delivery/projects/{p['id']}/status", json={"status": "Active", "reason": "reopen it"}).status_code == 409
